"""Tesoreria — import degli estratti conto PDF delle carte (American Express, Carta BCC, prepagata TASCA), v4.46.0.

Le singole spese vanno in `tesoreria_carte_spese` (non tra i movimenti bancari: in banca c'è già l'addebito mensile,
contato una volta nel consuntivo). Servono agli estratti conto dei fornitori (passo 2).
Il conto si riconosce dal formato del file (`TesoreriaConto.formato_estratto`). Per le carte di credito l'import
scrive il saldo alla data di chiusura (= importo dovuto) e toglie i saldi inseriti a mano nei giorni successivi
fino all'addebito, che quell'estratto sostituisce.
"""

import hashlib
import json
import re
import shutil
import uuid
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.revenue import User
from app.models.tesoreria import TesoreriaCartaImport, TesoreriaCartaSpesa, TesoreriaConto, TesoreriaSaldo
from app.routers.tesoreria_import import _pulisci_anteprime_scadute
from app.routers.tesoreria_shared import (
    da_salvare, esiste_file, euro, file_salvato, nome_sicuro, puo_importare, puo_vedere, storage_dir,
)
from app.services.tesoreria_carte_parser import ErroreCarta, EstrattoCarta, leggi_pdf

router = APIRouter()

ZERO = Decimal("0.00")
# saldi manuali sostituiti dall'estratto: dalla chiusura ai giorni successivi prima dell'estratto seguente
GIORNI_SALDI_SOSTITUITI = 27


def _leggi_o_400(contenuto: bytes) -> EstrattoCarta:
    try:
        return leggi_pdf(contenuto)
    except ErroreCarta as e:
        raise HTTPException(400, str(e))


def _conto(db: Session, est: EstrattoCarta) -> TesoreriaConto:
    conto = db.query(TesoreriaConto).filter(TesoreriaConto.formato_estratto == est.formato).first()
    if conto is None:
        raise HTTPException(400, f"Nessun conto impostato per gli estratti '{est.formato}' (HotelOS v5: Cash Flow → Impostazioni → Conti e fidi)")
    return conto


def _controlla_quadratura(est: EstrattoCarta):
    c = est.controllo
    if c and not c["ok"]:
        raise HTTPException(400, f"L'estratto non quadra ({c['dettaglio']}): righe lette {c['letto']}, attese "
                                 f"{c['atteso']}. Nessun dato importato: segnalare il file.")


def _presenti(db: Session, conto_id: int, impronte: list) -> set:
    if not impronte:
        return set()
    return {i for (i,) in db.query(TesoreriaCartaSpesa.impronta).filter(
        TesoreriaCartaSpesa.conto_id == conto_id, TesoreriaCartaSpesa.impronta.in_(impronte))}


def _saldi_sostituiti(db: Session, conto: TesoreriaConto, est: EstrattoCarta) -> list:
    """Saldi manuali che l'estratto sostituisce: carte di credito quello alla chiusura e quelli dei giorni dopo (fino
    all'addebito); prepagata solo quello del giorno in cui la lista è stata scaricata."""
    if est.data_saldo is None:
        return []
    giorni = 0 if est.formato == "tasca" else GIORNI_SALDI_SOSTITUITI
    return db.query(TesoreriaSaldo).filter(
        TesoreriaSaldo.conto_id == conto.id, TesoreriaSaldo.origine == "manuale",
        TesoreriaSaldo.data >= est.data_saldo,
        TesoreriaSaldo.data <= est.data_saldo + timedelta(days=giorni),
    ).order_by(TesoreriaSaldo.data).all()


def _riga_json(r) -> dict:
    return {"data_operazione": r.data_operazione.isoformat(),
            "data_registrazione": r.data_registrazione.isoformat() if r.data_registrazione else None,
            "descrizione": r.descrizione, "importo": euro(r.importo), "tipo": r.tipo, "carta": r.carta,
            "importo_valuta": euro(r.importo_valuta), "valuta": r.valuta}


def _gia_importato(db: Session, conto_id: int, sha: str):
    return db.query(TesoreriaCartaImport).filter_by(conto_id=conto_id, sha256=sha).first()


def _riepilogo(db: Session, conto: TesoreriaConto, est: EstrattoCarta) -> dict:
    presenti = _presenti(db, conto.id, [r.impronta for r in est.righe])
    nuove = [r for r in est.righe if r.impronta not in presenti]
    return {
        "conto": {"id": conto.id, "codice": conto.codice, "nome": conto.nome},
        "formato": est.formato, "numero_carta": est.numero_carta,
        "data_chiusura": est.data_chiusura.isoformat() if est.data_chiusura else None,
        "periodo_da": est.periodo_da.isoformat() if est.periodo_da else None,
        "periodo_a": est.periodo_a.isoformat() if est.periodo_a else None,
        "importo_dovuto": euro(est.importo_dovuto),
        "saldo": euro(est.saldo), "data_saldo": est.data_saldo.isoformat() if est.data_saldo else None,
        "data_addebito": est.data_addebito.isoformat() if est.data_addebito else None,
        "controllo": ({"ok": est.controllo["ok"], "letto": euro(est.controllo["letto"]),
                       "atteso": euro(est.controllo["atteso"]), "dettaglio": est.controllo["dettaglio"]}
                      if est.controllo else None),
        "n_righe": len(est.righe), "n_nuove": len(nuove), "n_gia_presenti": len(est.righe) - len(nuove),
        "totale_spese": euro(sum((r.importo for r in est.righe if r.tipo == "spesa"), ZERO)),
        "totale_costi": euro(sum((r.importo for r in est.righe if r.tipo == "costo"), ZERO)),
        "totale_ricariche": euro(-sum((r.importo for r in est.righe if r.tipo == "ricarica"), ZERO)),
        "saldi_sostituiti": [{"data": s.data.isoformat(), "saldo": euro(s.saldo)}
                             for s in _saldi_sostituiti(db, conto, est)],
        "righe": [dict(_riga_json(r), nuova=r.impronta not in presenti) for r in est.righe],
        "avvisi": est.avvisi,
        "_nuove": nuove,
    }


@router.post("/carte/import/anteprima")
async def anteprima_carta(file: UploadFile = File(...), db: Session = Depends(get_db), _=Depends(puo_importare)):
    contenuto = await file.read()
    if not contenuto:
        raise HTTPException(400, "File vuoto")
    est = _leggi_o_400(contenuto)
    _controlla_quadratura(est)
    conto = _conto(db, est)
    sha = hashlib.sha256(contenuto).hexdigest()
    dup = _gia_importato(db, conto.id, sha)
    _pulisci_anteprime_scadute()
    token = uuid.uuid4().hex
    d = storage_dir() / "_anteprima" / token
    d.mkdir(parents=True, exist_ok=True)
    (d / "file.pdf").write_bytes(contenuto)
    (d / "meta.json").write_text(json.dumps({"nome_file": nome_sicuro(file.filename), "sha256": sha,
                                             "tipo": "carta"}))
    out = _riepilogo(db, conto, est)
    out.pop("_nuove")
    out.update(token=token, nome_file=file.filename,
               gia_importato=({"id": dup.id, "data": dup.created_at.isoformat() if dup.created_at else None}
                              if dup else None))
    return out


def _leggi_anteprima(token: str) -> tuple:
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        raise HTTPException(400, "Token anteprima non valido")
    d = storage_dir() / "_anteprima" / token
    if not (d / "meta.json").exists() or not (d / "file.pdf").exists():
        raise HTTPException(410, "Anteprima scaduta o già confermata: ricaricare il file")
    return d, json.loads((d / "meta.json").read_text()), (d / "file.pdf").read_bytes()


@router.post("/carte/import/conferma")
def conferma_carta(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_importare)):
    d, meta, contenuto = _leggi_anteprima(body.get("token"))
    est = _leggi_o_400(contenuto)
    _controlla_quadratura(est)
    conto = _conto(db, est)
    dup = _gia_importato(db, conto.id, meta["sha256"])
    if dup:
        raise HTTPException(409, f"Questo file è già stato importato (import #{dup.id}): nessuna modifica.")
    riep = _riepilogo(db, conto, est)
    nuove = riep["_nuove"]
    utente_id = getattr(utente, "id", None)
    imp = TesoreriaCartaImport(
        conto_id=conto.id, formato=est.formato, nome_file=meta["nome_file"], sha256=meta["sha256"],
        data_chiusura=est.data_chiusura, periodo_da=est.periodo_da, periodo_a=est.periodo_a,
        importo_dovuto=est.importo_dovuto, data_addebito=est.data_addebito,
        n_righe=len(est.righe), n_nuove=len(nuove), n_gia_presenti=len(est.righe) - len(nuove),
        totale_spese=sum((r.importo for r in est.righe if r.tipo == "spesa"), ZERO),
        avvisi=est.avvisi or None, note=(body.get("note") or None), utente_id=utente_id,
    )
    copiato = None
    try:
        db.add(imp)
        db.flush()
        db.bulk_insert_mappings(TesoreriaCartaSpesa, [
            {"conto_id": conto.id, "import_id": imp.id, "data_operazione": r.data_operazione,
             "data_registrazione": r.data_registrazione, "descrizione": r.descrizione[:300], "importo": r.importo,
             "importo_valuta": r.importo_valuta, "valuta": r.valuta, "tipo": r.tipo, "carta": r.carta,
             "impronta": r.impronta}
            for r in nuove
        ])
        n_sostituiti = 0
        if est.data_saldo:
            for s in _saldi_sostituiti(db, conto, est):
                db.delete(s)
                n_sostituiti += 1
            db.flush()
            s = db.query(TesoreriaSaldo).filter_by(conto_id=conto.id, data=est.data_saldo).first()
            if s is None:
                s = TesoreriaSaldo(conto_id=conto.id, data=est.data_saldo)
                db.add(s)
            s.saldo, s.origine, s.import_id, s.carte_import_id = est.saldo, "import", None, imp.id
            s.note, s.utente_id = f"Estratto conto {meta['nome_file']}"[:500], utente_id
        anno = (est.data_chiusura or est.periodo_a or est.periodo_da).year
        dest = storage_dir() / "carte" / str(anno)
        dest.mkdir(parents=True, exist_ok=True)
        copiato = dest / f"{imp.id}_{meta['nome_file']}"
        shutil.copyfile(d / "file.pdf", copiato)
        imp.percorso = da_salvare(copiato)
        db.commit()
    except Exception:
        db.rollback()
        if copiato:
            copiato.unlink(missing_ok=True)
        raise
    shutil.rmtree(d, ignore_errors=True)
    return {"import_id": imp.id, "conto_id": conto.id, "n_nuove": len(nuove),
            "n_gia_presenti": len(est.righe) - len(nuove), "saldi_sostituiti": n_sostituiti,
            "saldo_scritto": euro(est.saldo) if est.data_saldo else None,
            "data_saldo": est.data_saldo.isoformat() if est.data_saldo else None}


@router.get("/carte/import")
def storico_carte(conto_id: int = None, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    q = db.query(TesoreriaCartaImport, TesoreriaConto, User.username) \
        .join(TesoreriaConto, TesoreriaConto.id == TesoreriaCartaImport.conto_id) \
        .outerjoin(User, User.id == TesoreriaCartaImport.utente_id)
    if conto_id:
        q = q.filter(TesoreriaCartaImport.conto_id == conto_id)
    collegate = dict(db.query(TesoreriaCartaSpesa.import_id, func.count(TesoreriaCartaSpesa.id))
                     .group_by(TesoreriaCartaSpesa.import_id).all())
    return [
        {"id": i.id, "conto_id": c.id, "conto_codice": c.codice, "conto_nome": c.nome, "formato": i.formato,
         "nome_file": i.nome_file, "ha_file": esiste_file(i.percorso),
         "data_chiusura": i.data_chiusura.isoformat() if i.data_chiusura else None,
         "periodo_da": i.periodo_da.isoformat() if i.periodo_da else None,
         "periodo_a": i.periodo_a.isoformat() if i.periodo_a else None,
         "importo_dovuto": euro(i.importo_dovuto),
         "data_addebito": i.data_addebito.isoformat() if i.data_addebito else None,
         "n_righe": i.n_righe, "n_nuove": i.n_nuove, "n_gia_presenti": i.n_gia_presenti,
         "n_collegate": collegate.get(i.id, 0), "totale_spese": euro(i.totale_spese),
         "avvisi": i.avvisi or [], "note": i.note, "utente": username,
         "created_at": i.created_at.isoformat() if i.created_at else None}
        for i, c, username in q.order_by(TesoreriaCartaImport.data_chiusura.desc().nullslast(),
                                         TesoreriaCartaImport.id.desc()).all()
    ]


@router.get("/carte/import/{import_id}/file")
def file_carta(import_id: int, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    imp = db.get(TesoreriaCartaImport, import_id)
    if not imp:
        raise HTTPException(404, "Import non trovato")
    if not esiste_file(imp.percorso):
        raise HTTPException(404, "File originale non disponibile")
    return FileResponse(file_salvato(imp.percorso), filename=imp.nome_file, media_type="application/pdf")


@router.delete("/carte/import/{import_id}")
def elimina_carta(import_id: int, conferma: bool = False, db: Session = Depends(get_db),
                  _=Depends(puo_importare)):
    """Elimina un import: le righe che ha inserito, il saldo che ha scritto, il file. I saldi manuali sostituiti
    non tornano (vanno reinseriti a mano se servono)."""
    imp = db.get(TesoreriaCartaImport, import_id)
    if not imp:
        raise HTTPException(404, "Import non trovato")
    if not conferma:
        raise HTTPException(400, "Eliminazione non confermata: aggiungere ?conferma=true")
    n_righe = db.query(TesoreriaCartaSpesa).filter(TesoreriaCartaSpesa.import_id == import_id) \
        .delete(synchronize_session=False)
    n_saldi = db.query(TesoreriaSaldo).filter(TesoreriaSaldo.carte_import_id == import_id) \
        .delete(synchronize_session=False)
    percorso = imp.percorso
    db.delete(imp)
    db.commit()
    if percorso:
        file_salvato(percorso).unlink(missing_ok=True)
    return {"import_id": import_id, "righe_eliminate": n_righe, "saldi_eliminati": n_saldi}


@router.get("/carte/spese")
def spese_carte(conto_id: int = None, da: str = None, a: str = None, tipo: str = None,
                db: Session = Depends(get_db), _=Depends(puo_vedere)):
    q = db.query(TesoreriaCartaSpesa, TesoreriaConto.codice) \
        .join(TesoreriaConto, TesoreriaConto.id == TesoreriaCartaSpesa.conto_id)
    if conto_id:
        q = q.filter(TesoreriaCartaSpesa.conto_id == conto_id)
    if da:
        q = q.filter(TesoreriaCartaSpesa.data_operazione >= da)
    if a:
        q = q.filter(TesoreriaCartaSpesa.data_operazione <= a)
    if tipo:
        q = q.filter(TesoreriaCartaSpesa.tipo == tipo)
    return [dict(_riga_json(s), id=s.id, conto_id=s.conto_id, conto_codice=codice, import_id=s.import_id)
            for s, codice in q.order_by(TesoreriaCartaSpesa.data_operazione, TesoreriaCartaSpesa.id).all()]
