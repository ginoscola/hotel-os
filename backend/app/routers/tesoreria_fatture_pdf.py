"""Cash Flow — PDF delle fatture originali dei fornitori esteri allegati alle autofatture TD16–19 (v4.57.0).

- POST /fatture/pdf-esteri: uno o più PDF, o ZIP di PDF (cartella scaricata da Drive). Ogni PDF è abbinato da solo
  (`services/tesoreria_fatture_pdf.abbina()`), già presente (stessa impronta sha256) o resta da abbinare: questi restano
  in area temporanea 24 h con un token (`_anteprima/pdf_{token}`), per sceglierli a mano. File che non sono PDF ignorati.
- GET /fatture/pdf-esteri/autofatture: autofatture estere per la scelta a mano (con o senza PDF già allegato).
- GET /fatture/pdf-esteri/storico: PDF caricati, dal più recente, con l'autofattura a cui sono allegati (v4.61.0).
- POST /fatture/pdf-esteri/assegna {token, chiave, fattura_id}: abbinamento a mano di un PDF rimasto in sospeso.
- POST /fatture/{id}/pdf-estero: PDF allegato direttamente a un'autofattura (dalla scheda della fattura).
- GET /fatture/pdf-esteri/{id}/file (nel browser), DELETE /fatture/pdf-esteri/{id}?conferma=true.
`pdf_esteri_di()` serve a `GET /fatture/{id}` e `/fatture/{id}/documento` (tesoreria_fatture.py).
"""

import hashlib
import json
import re
import shutil
import uuid
from typing import List

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.revenue import User
from app.models.tesoreria import TesoreriaFattura, TesoreriaFatturaPdf
from app.routers.tesoreria_import import _pulisci_anteprime_scadute
from app.routers.tesoreria_shared import (
    da_salvare, esiste_file, euro, file_salvato, nome_sicuro, puo_importare, puo_vedere, storage_dir,
)
from app.services.tesoreria_fatture_pdf import TIPI_ESTERI, abbina, file_pdf, leggi_pdf

router = APIRouter()

MAX_FILE = 200


def _autofatture(db: Session) -> list:
    return (db.query(TesoreriaFattura).filter(TesoreriaFattura.tipo_documento.in_(TIPI_ESTERI))
            .order_by(TesoreriaFattura.data_documento.desc(), TesoreriaFattura.id.desc()).all())


def _fattura_json(f: TesoreriaFattura) -> dict:
    return {"fattura_id": f.id, "fornitore": f.cedente_denominazione, "numero": f.numero,
            "data": f.data_documento.isoformat(), "imponibile": euro(f.imponibile), "totale": euro(f.totale),
            "collegate": f.fatture_collegate or []}


def _salva(db: Session, f: TesoreriaFattura, nome: str, dati: bytes, sha: str, modo: str, utente) -> TesoreriaFatturaPdf:
    cartella = storage_dir() / "fatture_estere" / str(f.data_documento.year)
    cartella.mkdir(parents=True, exist_ok=True)
    nome = nome_sicuro(nome)
    if not nome.lower().endswith(".pdf"):
        nome += ".pdf"
    percorso = cartella / f"{sha[:12]}_{nome}"
    percorso.write_bytes(dati)
    r = TesoreriaFatturaPdf(fattura_id=f.id, nome_file=nome, sha256=sha, percorso=da_salvare(percorso), dimensione=len(dati),
                            abbinamento=modo, utente_id=getattr(utente, "id", None))
    db.add(r)
    db.flush()
    return r


def pdf_esteri_di(db: Session, fattura_id: int) -> list:
    return [{"id": p.id, "nome": p.nome_file, "dimensione": p.dimensione, "abbinamento": p.abbinamento}
            for p in db.query(TesoreriaFatturaPdf).filter_by(fattura_id=fattura_id).order_by(TesoreriaFatturaPdf.id)]


@router.post("/fatture/pdf-esteri")
async def carica_pdf_esteri(files: List[UploadFile] = File(...), db: Session = Depends(get_db),
                            utente=Depends(puo_importare)):
    _pulisci_anteprime_scadute()
    pdf, ignorati = [], []
    for up in files:
        p, i = file_pdf(await up.read(), up.filename or "file.pdf")
        pdf += p
        ignorati += i
    if len(pdf) > MAX_FILE:
        raise HTTPException(400, f"Troppi PDF in una volta ({len(pdf)}): al massimo {MAX_FILE}")
    autofatture = _autofatture(db)
    con_pdf = {fid for (fid,) in db.query(TesoreriaFatturaPdf.fattura_id).distinct()}
    noti = {s for (s,) in db.query(TesoreriaFatturaPdf.sha256)}
    abbinati, gia_presenti, da_abbinare, sospesi = [], [], [], {}
    for nome, dati in pdf:
        sha = hashlib.sha256(dati).hexdigest()
        if sha in noti:
            gia_presenti.append(nome)
            continue
        noti.add(sha)
        try:
            lettura = leggi_pdf(dati)
        except Exception:      # PDF rovinato o protetto: si abbina a mano
            lettura = None
        scelta, cand = abbina([f for f in autofatture if f.id not in con_pdf], lettura) if lettura else (None, [])
        if scelta is not None:
            _salva(db, scelta, nome, dati, sha, "automatico", utente)
            con_pdf.add(scelta.id)
            abbinati.append({"nome": nome, **_fattura_json(scelta)})
            continue
        chiave = f"{len(sospesi):03d}"
        sospesi[chiave] = {"nome": nome, "sha": sha}
        gia = [f for f in autofatture if f.id in con_pdf and lettura and f in abbina([f], lettura)[1]]
        da_abbinare.append({
            "chiave": chiave, "nome": nome, "illeggibile": lettura is None,
            "date": sorted(d.isoformat() for d in lettura.date) if lettura else [],
            "candidate": [f.id for f in cand],
            "nota": (f"compatibile con {gia[0].cedente_denominazione} n. {gia[0].numero}, che ha già un PDF" if gia else
                     "più autofatture compatibili" if len(cand) > 1 else None),
        })
        sospesi[chiave]["dati"] = dati
    token = None
    if sospesi:
        token = uuid.uuid4().hex
        d = storage_dir() / "_anteprima" / f"pdf_{token}"
        d.mkdir(parents=True, exist_ok=True)
        for chiave, s in sospesi.items():
            (d / f"{chiave}.pdf").write_bytes(s.pop("dati"))
        (d / "meta.json").write_text(json.dumps(sospesi))
    db.commit()
    return {"abbinati": abbinati, "gia_presenti": gia_presenti, "da_abbinare": da_abbinare, "ignorati": ignorati,
            "token": token}


@router.get("/fatture/pdf-esteri/autofatture")
def autofatture_estere(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    con_pdf = {fid for (fid,) in db.query(TesoreriaFatturaPdf.fattura_id).distinct()}
    return [{**_fattura_json(f), "ha_pdf": f.id in con_pdf} for f in _autofatture(db)]


@router.get("/fatture/pdf-esteri/storico")
def storico_pdf_esteri(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    q = (db.query(TesoreriaFatturaPdf, TesoreriaFattura, User.username)
         .join(TesoreriaFattura, TesoreriaFattura.id == TesoreriaFatturaPdf.fattura_id)
         .outerjoin(User, User.id == TesoreriaFatturaPdf.utente_id)
         .order_by(TesoreriaFatturaPdf.created_at.desc(), TesoreriaFatturaPdf.id.desc()))
    return [{"id": p.id, "nome": p.nome_file, "abbinamento": p.abbinamento, "utente": utente,
             "created_at": p.created_at.isoformat() if p.created_at else None, **_fattura_json(f)}
            for p, f, utente in q]


@router.post("/fatture/pdf-esteri/assegna")
def assegna(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_importare)):
    token, chiave = str(body.get("token") or ""), str(body.get("chiave") or "")
    if not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"\d{3}", chiave):
        raise HTTPException(400, "Richiesta non valida")
    d = storage_dir() / "_anteprima" / f"pdf_{token}"
    if not (d / "meta.json").exists() or not (d / f"{chiave}.pdf").exists():
        raise HTTPException(410, "Caricamento scaduto o PDF già abbinato: ricaricare il PDF")
    f = db.get(TesoreriaFattura, int(body.get("fattura_id") or 0))
    if not f or f.tipo_documento not in TIPI_ESTERI:
        raise HTTPException(404, "Autofattura non trovata")
    meta = json.loads((d / "meta.json").read_text())[chiave]
    if db.query(TesoreriaFatturaPdf).filter_by(sha256=meta["sha"]).first():
        raise HTTPException(409, "Questo PDF è già allegato a un'altra fattura")
    r = _salva(db, f, meta["nome"], (d / f"{chiave}.pdf").read_bytes(), meta["sha"], "manuale", utente)
    db.commit()
    (d / f"{chiave}.pdf").unlink(missing_ok=True)
    if not any(d.glob("*.pdf")):
        shutil.rmtree(d, ignore_errors=True)
    return {"id": r.id, **_fattura_json(f)}


@router.post("/fatture/{fattura_id}/pdf-estero")
async def allega(fattura_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                 utente=Depends(puo_importare)):
    f = db.get(TesoreriaFattura, fattura_id)
    if not f:
        raise HTTPException(404, "Fattura non trovata")
    if f.tipo_documento not in TIPI_ESTERI:
        raise HTTPException(400, "Il PDF del fornitore estero si allega solo alle autofatture TD16–TD19")
    dati = await file.read()
    if dati[:5] != b"%PDF-":
        raise HTTPException(400, "Il file non è un PDF")
    sha = hashlib.sha256(dati).hexdigest()
    altro = db.query(TesoreriaFatturaPdf).filter_by(sha256=sha).first()
    if altro:
        raise HTTPException(409, "Questo PDF è già allegato" + (" a questa fattura" if altro.fattura_id == f.id else
                                                                " a un'altra fattura"))
    r = _salva(db, f, file.filename or "fattura.pdf", dati, sha, "manuale", utente)
    db.commit()
    return {"id": r.id}


@router.get("/fatture/pdf-esteri/{pdf_id}/file")
def file_pdf_estero(pdf_id: int, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    r = db.get(TesoreriaFatturaPdf, pdf_id)
    if not r or not esiste_file(r.percorso):
        raise HTTPException(404, "PDF non disponibile")
    return Response(file_salvato(r.percorso).read_bytes(), media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{nome_sicuro(r.nome_file)}"', "X-Content-Type-Options": "nosniff"})


@router.delete("/fatture/pdf-esteri/{pdf_id}")
def elimina(pdf_id: int, conferma: bool = Query(False), db: Session = Depends(get_db), _=Depends(puo_importare)):
    if not conferma:
        raise HTTPException(400, "Aggiungere ?conferma=true")
    r = db.get(TesoreriaFatturaPdf, pdf_id)
    if not r:
        raise HTTPException(404, "PDF non trovato")
    percorso = file_salvato(r.percorso)
    db.delete(r)
    db.commit()
    percorso.unlink(missing_ok=True)
    return {"ok": True}
