"""Tesoreria — documenti fiscali in PDF (v4.41.0; quietanze F24 e F23 in v4.42.0, solo archivio): carica → lettura automatica → conferma → dati inseriti, PDF
archiviato con nome leggibile e registro di cosa è stato inserito.

Endpoint (prefix /tesoreria):
  GET    /documenti-fiscali                 → {da_confermare (con la proposta), da_verificare, archivio}
  GET    /documenti-fiscali/riepilogo       → {da_confermare, da_verificare} (avviso in Home)
  POST   /documenti-fiscali                 file multipli → {caricati, doppioni}
  POST   /documenti-fiscali/{id}/conferma   → inserisce i dati della proposta e archivia
  POST   /documenti-fiscali/{id}/archivia   {nota} → archivia senza inserire (documento già trattato a mano)
  DELETE /documenti-fiscali/{id}            → toglie un documento non ancora archiviato
  GET    /documenti-fiscali/{id}/file       → il PDF

Lettura in services/tesoreria_documenti_parser.py. I documenti "da verificare" (non riconosciuti, scansioni,
controlli non riusciti) li elabora Claude con la skill `/documenti-fiscali` (.claude/skills/documenti-fiscali):
`imposta_lettura()` scrive la lettura fatta da Claude e il documento passa a "da confermare".
"""

import hashlib
import shutil
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.attivita import AttivitaFatta
from app.models.revenue import User
from app.models.tesoreria import TesoreriaDocumentoFiscale, TesoreriaImpegno
from app.routers.attivita import _catalogo as catalogo_attivita
from app.routers.tesoreria_impegni import (applica_avviso_tari, genera_impegni, leggi_parametri, ricalcola_credito,
                                           scrivi_parametri)
from app.routers.tesoreria_impegni_abbina import abbina_impegni
from app.routers.tesoreria_piani import sincronizza_piani
from app.routers.tesoreria_shared import nome_sicuro, puo_importare, puo_vedere, storage_dir
from app.services.attivita import occorrenze
from app.services.tesoreria_documenti_parser import leggi_documento
from app.services.tesoreria_tari_parser import AvvisoTari, RataTari
from app.utils.locale_it import formatta_data_it, formatta_euro_it

router = APIRouter()

CARTELLA = "documenti_fiscali"
GIORNI_CREDITO_IVA = 10      # il credito annuo oltre 5.000 € si compensa dal 10° giorno dopo la presentazione
NOMI_TIPO = {"iva": "Dichiarazione IVA", "redditi_sc": "Redditi SC", "irap": "IRAP", "tari": "Avviso TARI",
             "f24": "Quietanza F24", "f23": "Modello F23", "sconosciuto": "Non riconosciuto"}
# Ricevute di versamento: solo archivio (decisione dell'utente, 09/11 e 02/12/2026). I pagamenti si abbinano dalla
# banca e il residuo del credito IVA si aggiorna con l'attività mensile `credito_iva`.
VERSAMENTI = ("f24", "f23")


def _base() -> Path:
    return storage_dir() / CARTELLA


# ── Proposta: cosa succede confermando ─────────────────────────────────────────

def _superata(db: Session, doc: TesoreriaDocumentoFiscale) -> Optional[TesoreriaDocumentoFiscale]:
    """Dichiarazione dello stesso tipo e anno, presentata dopo e già archiviata (integrativa/correttiva)."""
    if doc.tipo not in ("iva", "redditi_sc", "irap") or doc.data_presentazione is None:
        return None
    return db.query(TesoreriaDocumentoFiscale).filter(
        TesoreriaDocumentoFiscale.tipo == doc.tipo, TesoreriaDocumentoFiscale.anno_imposta == doc.anno_imposta,
        TesoreriaDocumentoFiscale.quadro == doc.quadro, TesoreriaDocumentoFiscale.stato == "archiviato",
        TesoreriaDocumentoFiscale.data_presentazione > doc.data_presentazione,
        TesoreriaDocumentoFiscale.id != doc.id).first()


def _euro(v) -> str:
    return "—" if v is None else formatta_euro_it(Decimal(str(v)))


def _descrivi_crediti(crediti: list) -> str:
    if not crediti:
        return "nessun credito"
    return "; ".join(
        f"{_euro(c['importo'])} intero dal {formatta_data_it(date.fromisoformat(c['disponibile_dal']))}"
        + (f", 5.000 € dal {formatta_data_it(date.fromisoformat(c['anticipabile_dal']))}" if c.get("anticipabile_dal") else "")
        for c in crediti)


def proposta(db: Session, doc: TesoreriaDocumentoFiscale, parametri: dict, oggi: date) -> dict:
    """{righe: [{campo, prima, dopo}], nota, modifiche} — `modifiche` = cosa scrivere, None = solo archivio."""
    v = doc.valori or {}
    solo = lambda nota: {"righe": [], "nota": nota, "modifiche": None}   # noqa: E731
    if doc.tipo in VERSAMENTI:
        return solo("Ricevuta di versamento: solo archivio. I pagamenti si abbinano dalla banca, il credito IVA "
                    "residuo si aggiorna con l'attività mensile.")
    if not v:
        return solo("Nessun dato da inserire (altro quadro o frontespizio): solo archivio.")
    sup = _superata(db, doc)
    if sup:
        return solo(f"Superata dalla dichiarazione presentata il {formatta_data_it(sup.data_presentazione)}: solo archivio.")

    if doc.tipo in ("redditi_sc", "irap"):
        chiave, nome = ("ires", "IRES") if doc.tipo == "redditi_sc" else ("irap", "IRAP")
        prima = parametri["imposte"].get(chiave, {}).get(str(doc.anno_imposta))
        dopo = Decimal(v[chiave])
        riga = {"campo": f"{nome} {doc.anno_imposta} da dichiarazione (Dati fiscali)", "prima": _euro(prima),
                "dopo": _euro(dopo)}
        if prima is not None and Decimal(str(prima)) == dopo:
            return {"righe": [riga], "nota": "Valore già presente: niente da cambiare.", "modifiche": None}
        return {"righe": [riga], "nota": "Ricalcola acconti e saldo nel calendario fiscale.",
                "modifiche": {"imposta": (chiave, str(doc.anno_imposta), float(dopo))}}

    if doc.tipo == "iva":
        anno = doc.anno_imposta
        if anno + 1 < oggi.year:
            return solo("Dichiarazione di anni passati: il credito è già stato usato o riportato, solo archivio.")
        dopo_pres = [d for d in parametri["credito_iva_aggiornamenti"] if d >= doc.data_presentazione.isoformat()]
        if dopo_pres:
            return solo(f"Già considerata: il residuo del credito IVA è stato aggiornato il "
                        f"{formatta_data_it(date.fromisoformat(max(dopo_pres)))}, dopo la presentazione. Solo archivio.")
        restano = [c for c in parametri["crediti_iva"] if c["disponibile_dal"] >= f"{anno + 2}-01-01"]
        credito = Decimal(v["credito_iva"])
        nuovi = list(restano)
        if credito > 0:
            nuovi.insert(0, {"importo": float(credito),
                             "disponibile_dal": (doc.data_presentazione + timedelta(days=GIORNI_CREDITO_IVA)).isoformat(),
                             "anticipabile_dal": f"{anno + 1}-01-01"})
        return {"righe": [{"campo": "Crediti IVA (Dati fiscali)", "prima": _descrivi_crediti(parametri["crediti_iva"]),
                           "dopo": _descrivi_crediti(nuovi)}],
                "nota": (f"Il credito VL33 comprende già il residuo dell'anno prima: le righe precedenti vengono "
                         f"sostituite. Se nel {anno + 1} è già stata usata una parte dei primi 5.000 €, correggere "
                         f"la riga col residuo del gestionale."),
                "modifiche": {"crediti_iva": nuovi}}

    if doc.tipo == "tari":
        prefisso = f"tari:{doc.anno_imposta}:{v['fase']}"
        gia = db.query(TesoreriaImpegno).filter(TesoreriaImpegno.codice.like(f"{prefisso}%"),
                                                TesoreriaImpegno.fonte == "avviso",
                                                TesoreriaImpegno.base_stima == f"Avviso n. {v['numero']}").count()
        if gia:
            return solo("Avviso già caricato in Cash Flow → Impegni: solo archivio.")
        return {"righe": [{"campo": f"TARI {doc.anno_imposta} {v['fase']} rata {r['numero'].lower()}",
                           "prima": "stima", "dopo": f"{_euro(r['importo'])} entro il "
                                                     f"{formatta_data_it(date.fromisoformat(r['scadenza']))}"}
                          for r in v["rate"]],
                "nota": "Le rate sostituiscono la stima negli Impegni.", "modifiche": {"tari": True}}
    return solo("Tipo di documento senza dati da inserire.")


# ── Archivio e attività ────────────────────────────────────────────────────────

def _nome_archivio(doc: TesoreriaDocumentoFiscale) -> tuple:
    """(cartella relativa a _base(), nome file leggibile)."""
    a, v = doc.anno_imposta, doc.valori or {}
    if a is None:                         # documento da verificare archiviato senza dati
        return f"altri/{date.today().year}", doc.nome_file
    if doc.tipo in VERSAMENTI and doc.data_presentazione and v:
        if doc.tipo == "f24":
            return f"versamenti/{a}", f"F24_{doc.data_presentazione:%Y%m%d}_{v['protocollo']}-{v['progressivo']}.pdf"
        return f"versamenti/{a}", f"F23_{doc.data_presentazione:%Y%m%d}_{v['saldo'].replace('.', ',')}.pdf"
    if doc.tipo == "iva":
        return f"dichiarazioni/{a + 1}", (f"IVA_{a + 1}_anno{a}_{v.get('tipo_dichiarazione', 'dichiarazione')}_"
                                          f"{doc.data_presentazione:%Y%m%d}.pdf")
    if doc.tipo == "redditi_sc":
        return f"dichiarazioni/{a + 1}", f"RedditiSC_{a + 1}_anno{a}_{doc.quadro}.pdf"
    if doc.tipo == "irap":
        return f"dichiarazioni/{a + 1}", f"IRAP_{a + 1}_anno{a}.pdf"
    if doc.tipo == "tari":
        return f"tari/{a}", f"TARI_{a}_{v.get('fase')}_avviso{v.get('numero')}.pdf"
    return f"altri/{date.today().year}", doc.nome_file


def _sposta_in_archivio(doc: TesoreriaDocumentoFiscale) -> None:
    cartella, nome = _nome_archivio(doc)
    dest_dir = _base() / cartella
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, n = dest_dir / nome, 2
    while dest.exists():
        dest = dest_dir / f"{Path(nome).stem}_{n}{Path(nome).suffix}"
        n += 1
    shutil.move(str(storage_dir() / doc.percorso), dest)
    doc.percorso = str(dest.relative_to(storage_dir()))


def _spunta(db: Session, codice: str, anno: int, utente_id: Optional[int]) -> Optional[date]:
    att = next((a for a in catalogo_attivita(db) if a.codice == codice), None)
    if att is None or att.mese is None:
        return None
    occ = occorrenze(att, anno, att.mese, {})
    if not occ:
        return None
    scadenza = occ[0].scadenza
    if not db.query(AttivitaFatta).filter(AttivitaFatta.codice == codice, AttivitaFatta.scadenza == scadenza).first():
        db.add(AttivitaFatta(codice=codice, scadenza=scadenza, utente_id=utente_id))
    return scadenza


def _archiviati(db: Session, tipo: str, anno: int, quadro: Optional[str] = None) -> bool:
    q = db.query(TesoreriaDocumentoFiscale).filter(
        TesoreriaDocumentoFiscale.tipo == tipo, TesoreriaDocumentoFiscale.anno_imposta == anno,
        TesoreriaDocumentoFiscale.stato == "archiviato")
    if quadro:
        q = q.filter(TesoreriaDocumentoFiscale.quadro == quadro)
    return q.count() > 0


def _spunta_attivita(db: Session, doc: TesoreriaDocumentoFiscale, utente_id: Optional[int]) -> list:
    """Attività dello scadenziario chiuse dal documento (Redditi: servono sia il quadro RN sia l'IRAP)."""
    a = doc.anno_imposta
    if a is None:
        return []
    fatte = []
    if doc.tipo == "iva":
        fatte.append(("dich_iva", _spunta(db, "dich_iva", a + 1, utente_id)))
    elif doc.tipo in ("redditi_sc", "irap") and _archiviati(db, "redditi_sc", a, "RN") and _archiviati(db, "irap", a, "IR"):
        fatte.append(("redditi", _spunta(db, "redditi", a + 1, utente_id)))
    elif doc.tipo == "tari" and (doc.valori or {}).get("fase") in ("acconto", "conguaglio"):
        codice = f"tari_{doc.valori['fase']}"
        fatte.append((codice, _spunta(db, codice, a, utente_id)))
    return [f"{c} {formatta_data_it(s)}" for c, s in fatte if s]


def _archivia(db: Session, doc: TesoreriaDocumentoFiscale, esito: dict, utente_id: Optional[int]) -> None:
    _sposta_in_archivio(doc)
    doc.stato, doc.archiviato_at, doc.utente_id = "archiviato", datetime.now(timezone.utc), utente_id
    db.flush()
    esito["attivita"] = _spunta_attivita(db, doc, utente_id)
    doc.esito = esito     # assegnato una volta sola: un JSON modificato sul posto non verrebbe salvato


def conferma_documento(db: Session, doc: TesoreriaDocumentoFiscale, utente_id: Optional[int]) -> dict:
    """Inserisce i dati della proposta, ricalcola il calendario fiscale e archivia. Senza commit."""
    if doc.stato != "da_confermare":
        raise HTTPException(400, "Il documento non è da confermare")
    oggi = date.today()
    parametri = leggi_parametri(db)
    p = proposta(db, doc, parametri, oggi)
    m = p["modifiche"]
    if m:
        if "imposta" in m:
            chiave, anno, valore = m["imposta"]
            parametri["imposte"].setdefault(chiave, {})[anno] = valore
            scrivi_parametri(db, parametri)
        elif "crediti_iva" in m:
            parametri["crediti_iva"] = m["crediti_iva"]
            scrivi_parametri(db, parametri)
        elif "tari" in m:
            v = doc.valori
            avviso = AvvisoTari(v["numero"], doc.data_presentazione, doc.anno_imposta, v["fase"], Decimal(v["totale"]),
                                [RataTari(r["numero"], date.fromisoformat(r["scadenza"]), Decimal(r["importo"]))
                                 for r in v["rate"]])
            applica_avviso_tari(db, avviso, v["fase"], utente_id)
        db.flush()
        genera_impegni(db, oggi)
        sincronizza_piani(db, oggi)
        abbina_impegni(db)
        ricalcola_credito(db, oggi)
    esito = {"inserito": bool(m), "righe": p["righe"], "nota": p["nota"]}
    _archivia(db, doc, esito, utente_id)
    return esito


def imposta_lettura(db: Session, doc_id: int, *, tipo: str, anno_imposta: int, valori: dict,
                    data_presentazione: Optional[date] = None, quadro: Optional[str] = None,
                    descrizione: Optional[str] = None) -> TesoreriaDocumentoFiscale:
    """Per la skill di Claude: lettura fatta a mano di un documento "da verificare", che passa a "da confermare"
    (la conferma resta all'utente, da HotelOS). Stessi `valori` del lettore automatico. Senza commit."""
    doc = db.get(TesoreriaDocumentoFiscale, doc_id)
    if doc is None or doc.stato == "archiviato":
        raise ValueError("Documento inesistente o già archiviato")
    doc.tipo, doc.anno_imposta, doc.valori, doc.quadro = tipo, anno_imposta, valori, quadro
    doc.data_presentazione = data_presentazione or doc.data_presentazione
    doc.descrizione = (descrizione or doc.descrizione)[:255]
    doc.stato, doc.motivo = "da_confermare", "Letto da Claude: controllare i valori prima di confermare"
    db.flush()
    return doc


# ── Endpoint ───────────────────────────────────────────────────────────────────

def _json(db: Session, doc: TesoreriaDocumentoFiscale, parametri: dict, oggi: date) -> dict:
    out = {
        "id": doc.id, "nome_file": doc.nome_file, "tipo": doc.tipo, "tipo_nome": NOMI_TIPO.get(doc.tipo, doc.tipo),
        "descrizione": doc.descrizione, "anno_imposta": doc.anno_imposta, "quadro": doc.quadro,
        "data_presentazione": doc.data_presentazione.isoformat() if doc.data_presentazione else None,
        "stato": doc.stato, "motivo": doc.motivo, "esito": doc.esito, "percorso": doc.percorso,
        "tributi": (doc.valori or {}).get("tributi") if doc.tipo in VERSAMENTI else None,
        "caricato_il": doc.created_at.isoformat() if doc.created_at else None,
        "archiviato_il": doc.archiviato_at.isoformat() if doc.archiviato_at else None,
    }
    if doc.stato == "da_confermare":
        p = proposta(db, doc, parametri, oggi)
        out["proposta"] = {"righe": p["righe"], "nota": p["nota"], "inserisce": p["modifiche"] is not None}
    return out


@router.get("/documenti-fiscali")
def lista_documenti(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    parametri, oggi = leggi_parametri(db), date.today()
    docs = db.query(TesoreriaDocumentoFiscale).order_by(TesoreriaDocumentoFiscale.created_at.desc(),
                                                        TesoreriaDocumentoFiscale.id.desc()).all()
    per_stato = {"da_confermare": [], "da_verificare": [], "archiviato": []}
    for d in docs:
        per_stato.setdefault(d.stato, []).append(_json(db, d, parametri, oggi))
    return {"da_confermare": per_stato["da_confermare"], "da_verificare": per_stato["da_verificare"],
            "archivio": per_stato["archiviato"]}


@router.get("/documenti-fiscali/riepilogo")
def riepilogo_documenti(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    q = db.query(TesoreriaDocumentoFiscale.stato)
    stati = [s for (s,) in q.filter(TesoreriaDocumentoFiscale.stato != "archiviato")]
    return {"da_confermare": stati.count("da_confermare"), "da_verificare": stati.count("da_verificare")}


@router.post("/documenti-fiscali")
async def carica_documenti(files: list[UploadFile] = File(...), db: Session = Depends(get_db),
                           utente: User = Depends(puo_importare)):
    caricati, doppioni = [], []
    for f in files:
        contenuto = await f.read()
        nome = nome_sicuro(f.filename)
        if not contenuto:
            doppioni.append({"nome_file": nome, "motivo": "file vuoto"})
            continue
        letto = leggi_documento(contenuto)
        uguale = db.query(TesoreriaDocumentoFiscale).filter(TesoreriaDocumentoFiscale.firma == letto.firma).first()
        if uguale:
            doppioni.append({"nome_file": nome, "motivo": f"uguale a «{uguale.nome_file}» ({uguale.descrizione})"})
            continue
        sha = hashlib.sha256(contenuto).hexdigest()
        cartella = _base() / "da_elaborare"
        cartella.mkdir(parents=True, exist_ok=True)
        dest = cartella / f"{sha[:12]}_{nome}"
        dest.write_bytes(contenuto)
        doc = TesoreriaDocumentoFiscale(
            nome_file=nome, percorso=str(dest.relative_to(storage_dir())), sha256=sha, firma=letto.firma,
            tipo=letto.tipo, descrizione=letto.descrizione[:255], anno_imposta=letto.anno_imposta,
            data_presentazione=letto.data_presentazione, quadro=letto.quadro, valori=letto.valori or None,
            stato="da_confermare" if letto.sicuro else "da_verificare", motivo=letto.motivo,
            utente_id=getattr(utente, "id", None))
        db.add(doc)
        db.flush()
        caricati.append({"id": doc.id, "nome_file": nome, "descrizione": doc.descrizione, "stato": doc.stato,
                         "motivo": doc.motivo})
    db.commit()
    return {"caricati": caricati, "doppioni": doppioni}


def _doc_o_404(db: Session, doc_id: int) -> TesoreriaDocumentoFiscale:
    doc = db.get(TesoreriaDocumentoFiscale, doc_id)
    if doc is None:
        raise HTTPException(404, "Documento non trovato")
    return doc


@router.post("/documenti-fiscali/{doc_id}/conferma")
def conferma(doc_id: int, db: Session = Depends(get_db), utente: User = Depends(puo_importare)):
    esito = conferma_documento(db, _doc_o_404(db, doc_id), getattr(utente, "id", None))
    db.commit()
    return esito


class CorpoArchivia(BaseModel):
    nota: str = ""


@router.post("/documenti-fiscali/{doc_id}/archivia")
def archivia(doc_id: int, corpo: CorpoArchivia, db: Session = Depends(get_db), utente: User = Depends(puo_importare)):
    doc = _doc_o_404(db, doc_id)
    if doc.stato == "archiviato":
        raise HTTPException(400, "Documento già archiviato")
    esito = {"inserito": False, "righe": [], "nota": corpo.nota.strip() or "Archiviato senza inserire dati."}
    _archivia(db, doc, esito, getattr(utente, "id", None))
    db.commit()
    return esito


@router.delete("/documenti-fiscali/{doc_id}")
def elimina(doc_id: int, db: Session = Depends(get_db), _=Depends(puo_importare)):
    doc = _doc_o_404(db, doc_id)
    if doc.stato == "archiviato":
        raise HTTPException(400, "I documenti archiviati non si eliminano: sono il registro dei dati inseriti")
    (storage_dir() / doc.percorso).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
    return {"ok": True}


@router.get("/documenti-fiscali/{doc_id}/file")
def scarica(doc_id: int, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    doc = _doc_o_404(db, doc_id)
    percorso = storage_dir() / doc.percorso
    if not percorso.exists():
        raise HTTPException(404, "File non trovato sul disco")
    return FileResponse(percorso, media_type="application/pdf", filename=percorso.name)
