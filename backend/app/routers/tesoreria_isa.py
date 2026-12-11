"""Cash Flow — scheda ISA: rilevazione dati per lo studio (ex studi di settore, alberghi), un modulo per struttura.

Dati letti chiamando le funzioni esistenti: Revenue `_carica_righe()` (presenze e giorni), prenotazioni Welcome
con `_applica_filtri()` (vendite per canale), Corrispettivi `report_fatturati()` (tassa incassata, solo confronto).
Calcoli puri in `services/tesoreria_isa.py`. Anagrafica del dichiarante in `app_config['tesoreria_isa_anagrafica']`
(Admin → Cash Flow → Dati ISA), canali → gruppo di vendita in `app_config['tesoreria_isa_canali']`.
"""

import io
import json
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from reportlab.lib import colors as rl_colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.prenotazioni import PrenotazioneCancellata
from app.models.revenue import AppConfig, Hotel, HotelSeason
from app.models.rooms import Room
from app.models.tesoreria import TesoreriaCategoria, TesoreriaIsaValore, TesoreriaIsaVersamento, TesoreriaMovimento
from app.routers.corrispettivi_report import report_fatturati
from app.routers.dashboard import _carica_righe
from app.routers.prenotazioni import _applica_filtri
from app.routers.tesoreria_shared import euro, puo_modificare, puo_vedere
from app.services.tesoreria_isa import (
    CANALI_DEFAULT, CODICI_VOCI, GRUPPI_VENDITA, SOGLIA_ISTAT_PCT, VOCE_ISTAT, VOCI, chiave_canale, conta_giorni,
    decimale, percentuali_a_100, scostamento_pct, struttura_da_causale, vendite_per_gruppo,
)
from app.utils.locale_it import formatta_data_it, formatta_euro_it

router = APIRouter()

STRUTTURE = ("DPH", "CLB", "INT")
CATEGORIA_TASSA = "tassa_soggiorno"
CHIAVE_ANAGRAFICA = "tesoreria_isa_anagrafica"
CHIAVE_CANALI = "tesoreria_isa_canali"
CAMPI_ANAGRAFICA = ("dichiarante", "cf_dichiarante", "societa", "cf_societa", "comune", "provincia", "via", "civico")


def _finestra_tassa(anno: int) -> tuple:
    """Versamenti di competenza della stagione `anno`: dal 1/4 al 31/3 dell'anno dopo (il Comune si paga dopo il
    mese o il trimestre, a volte mesi dopo: il 2° trimestre 2025 è stato versato a novembre)."""
    return date(anno, 4, 1), date(anno + 1, 3, 31)


def _leggi_json(db: Session, chiave: str, default):
    riga = db.query(AppConfig).filter(AppConfig.key == chiave).first()
    if not riga:
        return default
    try:
        valore = json.loads(riga.value)
        return valore if isinstance(valore, type(default)) else default
    except ValueError:
        return default   # config corrotta: resta il default


def _scrivi_json(db: Session, chiave: str, valore, descrizione: str) -> None:
    riga = db.query(AppConfig).filter(AppConfig.key == chiave).first()
    testo = json.dumps(valore, ensure_ascii=False)
    if riga:
        riga.value = testo
    else:
        db.add(AppConfig(key=chiave, value=testo, description=descrizione))


def leggi_anagrafica(db: Session) -> dict:
    dati = _leggi_json(db, CHIAVE_ANAGRAFICA, {})
    return {c: str(dati.get(c) or "") for c in CAMPI_ANAGRAFICA}


def leggi_canali(db: Session) -> dict:
    return {**CANALI_DEFAULT, **_leggi_json(db, CHIAVE_CANALI, {})}


def _controlla(struttura: str) -> str:
    s = (struttura or "").upper()
    if s not in STRUTTURE:
        raise HTTPException(422, f"Struttura non valida: {struttura} (DPH, CLB o INT)")
    return s


# ── Calcoli dalle fonti ────────────────────────────────────────────────────────

def _versamenti_tassa(db: Session, anno: int) -> list:
    """Versamenti della tassa di soggiorno della stagione con la struttura (causale o scelta a mano)."""
    da, a = _finestra_tassa(anno)
    righe = (
        db.query(TesoreriaMovimento, TesoreriaIsaVersamento)
        .join(TesoreriaCategoria, TesoreriaCategoria.id == TesoreriaMovimento.categoria_id)
        .outerjoin(TesoreriaIsaVersamento, TesoreriaIsaVersamento.movimento_id == TesoreriaMovimento.id)
        .filter(TesoreriaCategoria.codice == CATEGORIA_TASSA, TesoreriaMovimento.data_contabile.between(da, a))
        .order_by(TesoreriaMovimento.data_contabile, TesoreriaMovimento.id)
        .all()
    )
    out = []
    for m, scelta in righe:
        dalla_causale = struttura_da_causale(m.descrizione)
        out.append({
            "id": m.id, "data": m.data_contabile.isoformat(), "importo": euro(m.importo),
            "descrizione": m.causale or m.descrizione, "_importo": m.importo,
            "struttura": scelta.struttura_code if scelta else dalla_causale,
            "origine": ("esclusa" if scelta.struttura_code is None else "a_mano") if scelta
            else ("causale" if dalla_causale else "da_assegnare"),
        })
    return out


def _tassa_incassata(db: Session, anno: int) -> dict:
    """{struttura: tassa incassata dai clienti nell'anno} dai Corrispettivi (solo confronto)."""
    r = report_fatturati(anno=anno, lordo=True, is_test=False, competenza=False, db=db, _=None)
    tot: dict = {}
    for m in r["mesi"]:
        for s, v in m["per_struttura"].items():
            tot[s] = tot.get(s, Decimal("0")) + Decimal(str(v.get("tassa_soggiorno") or 0))
    return tot


def _vendite(db: Session, struttura: str, anno: int, mappa: dict) -> dict:
    """Prenotazioni Welcome non cancellate con arrivo nell'anno, importo senza tassa di soggiorno, per canale."""
    q = _applica_filtri(db.query(PrenotazioneCancellata.canale_vendita, PrenotazioneCancellata.importo,
                                 PrenotazioneCancellata.dati_grezzi),
                        struttura, None, None, None, date(anno, 1, 1), date(anno, 12, 31), False, cancellata=False)
    righe = [(cv, decimale(imp) - decimale((grezzi or {}).get("Totale tassa soggiorno"))) for cv, imp, grezzi in q.all()]
    return vendite_per_gruppo(righe, mappa)


def calcola_isa(db: Session, anno: int, struttura: str) -> dict:
    """Valori del modulo ISA di una struttura: calcolati, a mano e finali, con fonti e avvisi."""
    hotel = db.query(Hotel).filter(Hotel.code == struttura).first()
    stagione = (db.query(HotelSeason).filter(HotelSeason.hotel_id == hotel.id, HotelSeason.season_year == anno).first()
                if hotel else None)
    avvisi = []
    auto: dict = {}
    fonti: dict = {}

    if stagione:
        auto["camere"] = Decimal(stagione.total_rooms)
        fonti["camere"] = "Camere della stagione (Admin → Stagioni)"
        righe = _carica_righe(db, struttura, da=stagione.open_date, a=stagione.close_date)
        g = conta_giorni(stagione.open_date, stagione.close_date, {r.data: r.pax for r in righe})
        periodo = f"{formatta_data_it(stagione.open_date)} – {formatta_data_it(stagione.close_date)}"
        auto["giorni_apertura"] = Decimal(g["apertura"])
        fonti["giorni_apertura"] = f"Stagione {periodo}, giorno di chiusura compreso"
        if righe:
            auto["presenze"] = Decimal(g["presenze"])
            fonti["presenze"] = "Revenue: persone notte per notte nella stagione"
            vuoti = g["senza_presenze"]
            auto["giorni_senza_presenze"] = Decimal(len(vuoti))
            fonti["giorni_senza_presenze"] = "Revenue: giorni della stagione con zero persone" + (
                f" ({', '.join(x.strftime('%d/%m') for x in vuoti[:12])}{'…' if len(vuoti) > 12 else ''})" if vuoti else "")
        if g["senza_dati"]:
            avvisi.append(f"{len(g['senza_dati'])} giorni della stagione senza dati Revenue (primo: "
                          f"{formatta_data_it(g['senza_dati'][0])}): presenze e giorni senza presenze da controllare.")
    else:
        avvisi.append(f"Nessuna stagione {anno} per {struttura} (Admin → Stagioni): camere, giorni e presenze non calcolati.")

    letti = db.query(func.sum(Room.posti_letto)).filter(Room.struttura_code == struttura, Room.attiva.is_(True)).scalar()
    if letti:
        auto["posti_letto"] = Decimal(letti)
        fonti["posti_letto"] = "Somma dei posti letto delle camere attive (Admin → Hotel e camere)"

    versamenti = _versamenti_tassa(db, anno)
    da_assegnare = [v for v in versamenti if v["origine"] == "da_assegnare"]
    auto["tassa_soggiorno"] = -sum((v["_importo"] for v in versamenti if v["struttura"] == struttura), Decimal("0"))
    da, a = _finestra_tassa(anno)
    fonti["tassa_soggiorno"] = (f"Versamenti al Comune in banca dal {formatta_data_it(da)} al {formatta_data_it(a)} "
                                "(categoria Tassa di soggiorno)")
    if da_assegnare:
        avvisi.append(f"{len(da_assegnare)} versamenti della tassa di soggiorno senza struttura: assegnarli qui sotto.")
    incassata = _tassa_incassata(db, anno).get(struttura)

    mappa = leggi_canali(db)
    vendite = _vendite(db, struttura, anno, mappa)
    perc = percentuali_a_100(vendite["gruppi"])
    for gr in GRUPPI_VENDITA:
        if perc[gr] is not None:
            auto[f"vendita_{gr}"] = perc[gr]
            fonti[f"vendita_{gr}"] = "Prenotazioni Welcome con arrivo nell'anno, per canale di vendita (senza tassa)"
    if vendite["da_classificare"]:
        avvisi.append("Canali di vendita senza gruppo, esclusi dalle percentuali: " + ", ".join(vendite["da_classificare"]))

    manuali = {r.voce: r.valore for r in db.query(TesoreriaIsaValore).filter(
        TesoreriaIsaValore.anno == anno, TesoreriaIsaValore.struttura_code == struttura)}

    voci = []
    for v in VOCI:
        c = v["codice"]
        automatico = auto.get(c) if v["auto"] else None
        manuale = manuali.get(c)
        valore = manuale if manuale is not None else automatico
        voci.append({**v, "automatico": euro(automatico), "manuale": euro(manuale), "valore": euro(valore),
                     "fonte": fonti.get(c) if v["auto"] else "Non nei dati di HotelOS: da inserire a mano"})
        if valore is None:
            avvisi.append(f"Manca: {v['etichetta']}.")

    somma_vendite = sum((Decimal(str(x["valore"])) for x in voci if x["tipo"] == "perc" and x["valore"] is not None),
                        Decimal("0"))
    if any(x["valore"] is not None for x in voci if x["tipo"] == "perc") and somma_vendite != 100:
        avvisi.append(f"Le percentuali di vendita sommano {somma_vendite} %, non 100 %.")

    istat = manuali.get(VOCE_ISTAT)
    presenze = next(x["valore"] for x in voci if x["codice"] == "presenze")
    scost = scostamento_pct(Decimal(str(presenze)) if presenze is not None else None, istat)
    if scost is not None and abs(scost) > SOGLIA_ISTAT_PCT:
        avvisi.append(f"Le presenze ({presenze:.0f}) differiscono del {scost} % da quelle ISTAT ({istat:.0f}): "
                      "lo studio vuole il dato ISTAT (tavola A).")

    return {
        "anno": anno, "struttura": struttura, "nome": hotel.name if hotel else struttura,
        "voci": voci,
        "istat": {"valore": euro(istat), "scostamento_pct": float(scost) if scost is not None else None},
        "versamenti": [{k: x for k, x in v.items() if not k.startswith("_")} for v in versamenti],
        "tassa_incassata": euro(incassata),
        "canali": [{"canale": c["canale"], "chiave": c["chiave"], "gruppo": c["gruppo"], "n": c["n"],
                    "importo": euro(c["importo"])} for c in vendite["canali"]],
        "avvisi": avvisi,
        "anagrafica_completa": all(leggi_anagrafica(db).values()),
    }


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.get("/isa")
def get_isa(anno: int = Query(..., ge=2020, le=2100), struttura: str = Query(...),
            db: Session = Depends(get_db), _=Depends(puo_vedere)):
    return calcola_isa(db, anno, _controlla(struttura))


class ValoreIsa(BaseModel):
    anno: int
    struttura: str
    voce: str
    valore: Optional[float] = None   # None = togli il valore a mano (torna il calcolo)


@router.put("/isa/valore")
def put_valore(body: ValoreIsa, db: Session = Depends(get_db), _=Depends(puo_modificare)):
    struttura = _controlla(body.struttura)
    if body.voce not in CODICI_VOCI:
        raise HTTPException(422, f"Voce non valida: {body.voce}")
    if body.valore is not None and body.valore < 0:
        raise HTTPException(422, "Il valore non può essere negativo")
    riga = db.query(TesoreriaIsaValore).filter_by(anno=body.anno, struttura_code=struttura, voce=body.voce).first()
    if body.valore is None:
        if riga:
            db.delete(riga)
    elif riga:
        riga.valore = Decimal(str(body.valore))
    else:
        db.add(TesoreriaIsaValore(anno=body.anno, struttura_code=struttura, voce=body.voce,
                                  valore=Decimal(str(body.valore))))
    db.commit()
    return calcola_isa(db, body.anno, struttura)


@router.put("/isa/versamenti/{movimento_id}")
def put_versamento(movimento_id: int, body: dict = Body(...), db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """`{"struttura": "DPH"|"CLB"|"INT"}` assegna, `{"struttura": null}` = altra stagione (escluso),
    `{"automatico": true}` torna alla struttura letta dalla causale."""
    if not db.get(TesoreriaMovimento, movimento_id):
        raise HTTPException(404, "Movimento non trovato")
    riga = db.query(TesoreriaIsaVersamento).filter_by(movimento_id=movimento_id).first()
    if body.get("automatico"):
        if riga:
            db.delete(riga)
    else:
        struttura = _controlla(body["struttura"]) if body.get("struttura") else None
        if riga:
            riga.struttura_code = struttura
        else:
            db.add(TesoreriaIsaVersamento(movimento_id=movimento_id, struttura_code=struttura))
    db.commit()
    return {"ok": True}


@router.put("/isa/canali")
def put_canale(body: dict = Body(...), db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """`{"chiave": "mrpreno", "gruppo": "diretta"}`; gruppo null = da classificare."""
    chiave = chiave_canale(body.get("chiave"))
    gruppo = body.get("gruppo")
    if not chiave or (gruppo is not None and gruppo not in GRUPPI_VENDITA):
        raise HTTPException(422, "Canale o gruppo non valido")
    salvati = _leggi_json(db, CHIAVE_CANALI, {})
    salvati[chiave] = gruppo
    _scrivi_json(db, CHIAVE_CANALI, salvati, "ISA: canale di vendita Welcome → gruppo (diretta, intermediata…)")
    db.commit()
    return leggi_canali(db)


@router.get("/isa/anagrafica")
def get_anagrafica(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    return leggi_anagrafica(db)


@router.put("/isa/anagrafica")
def put_anagrafica(body: dict = Body(...), db: Session = Depends(get_db), _=Depends(puo_modificare)):
    dati = {c: str(body.get(c) or "").strip()[:200] for c in CAMPI_ANAGRAFICA}
    _scrivi_json(db, CHIAVE_ANAGRAFICA, dati, "ISA: dichiarante e società per il modulo dello studio")
    db.commit()
    return dati


# ── PDF del modulo ────────────────────────────────────────────────────────────

def _testo_valore(v: dict) -> str:
    if v["valore"] is None:
        return "____________"
    if v["tipo"] == "euro":
        return formatta_euro_it(v["valore"])
    if v["tipo"] == "perc":
        return f"{v['valore']:.2f}".replace(".", ",") + " %"
    return f"{v['valore']:,.0f}".replace(",", ".")


@router.get("/isa/pdf")
def pdf_isa(anno: int = Query(..., ge=2020, le=2100), struttura: str = Query(...),
            db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Modulo dello studio compilato per una struttura (stessa impostazione del .docx «Rilevazione dati anno»)."""
    struttura = _controlla(struttura)
    d = calcola_isa(db, anno, struttura)
    an = leggi_anagrafica(db)
    vuoto = "______________________"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=40, bottomMargin=40, leftMargin=50, rightMargin=50,
                            title=f"ISA {anno} — {d['nome']}")
    stili = getSampleStyleSheet()
    p = stili["BodyText"].clone("isa", fontSize=10, leading=15)
    titolo = stili["Title"].clone("isa_t", fontSize=14, leading=18, spaceAfter=2)
    centro = p.clone("isa_c", alignment=1)
    destra = p.clone("isa_d", alignment=2)
    piccolo = p.clone("isa_p", fontSize=8, leading=10, textColor=rl_colors.grey)
    larghezza = A4[0] - doc.leftMargin - doc.rightMargin

    el = [
        Paragraph(f"Modello Redditi {anno + 1} relativo ai redditi prodotti nell'anno {anno}", centro),
        Paragraph("EX Studio di Settore – ISA – Alberghi", titolo),
        Paragraph(f"<b>Rilevazione dati relativi all'anno {anno}</b>", centro),
        Spacer(1, 14),
        Paragraph(f"Il sottoscritto <b>{an['dichiarante'] or vuoto}</b>", p),
        Paragraph(f"c.f. <b>{an['cf_dichiarante'] or vuoto}</b>", p),
        Paragraph("nella sua qualità di legale rappresentante della Società:", p),
        Paragraph(f"<b>{an['societa'] or vuoto}</b>", p),
        Paragraph(f"c.f. <b>{an['cf_societa'] or vuoto}</b>", p),
        Paragraph(f"avente sede in <b>{an['comune'] or vuoto}</b> ({an['provincia'] or '____'}) "
                  f"via <b>{an['via'] or vuoto}</b> n. <b>{an['civico'] or '____'}</b>, "
                  f"ai fini della compilazione del Modello ISA anno contabile {anno},", p),
        Spacer(1, 6),
        Paragraph("<b>D i c h i a r a</b> i seguenti dati relativi all'attività alberghiera svolta nell'anno "
                  f"nella struttura <b>{d['nome']}</b>.", p),
        Spacer(1, 8),
    ]
    per_codice = {v["codice"]: v for v in d["voci"]}
    righe = []
    for v in d["voci"]:
        if v["tipo"] == "perc":
            continue
        righe.append([Paragraph(v["etichetta"], p), Paragraph(f"<b>{_testo_valore(v)}</b>", destra)])
        if v["codice"] == "camere":
            righe.append([Paragraph("Nel caso di residence indicare n. di monolocali, bilocali, trilocali, quadrilocali",
                                    piccolo), Paragraph("—", destra)])
    stile = TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                        ("LINEBELOW", (0, 0), (-1, -1), 0.3, rl_colors.lightgrey)])
    el += [Table(righe, colWidths=[larghezza * 0.72, larghezza * 0.28], style=stile), Spacer(1, 12),
           Paragraph("<b>% sui ricavi</b> (indicata la percentuale, non l'importo)", p)]
    vendite = [[Paragraph(per_codice[c]["etichetta"], p), Paragraph(f"<b>{_testo_valore(per_codice[c])}</b>", destra)]
               for c in ("vendita_diretta", "vendita_intermediata", "vendita_vuoto_pieno", "vendita_allotment")]
    el += [Table(vendite, colWidths=[larghezza * 0.72, larghezza * 0.28], style=stile), Spacer(1, 36),
           Table([[Paragraph(f"Data: {date.today():%d/%m/%Y}", p),
                   Paragraph("_____________________________<br/>(il Dichiarante)", centro)]],
                 colWidths=[larghezza * 0.45, larghezza * 0.55])]
    doc.build(el)
    buf.seek(0)
    nome = f"ISA_{anno}_{struttura}.pdf"
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{nome}"'})
