"""Cash Flow — PDF delle fatture originali dei fornitori esteri allegati alle autofatture TD16–19 (v4.57.0).

Si caricano, si abbinano e si tolgono in HotelOS v5 (v4.70.0, stesse tabelle e stessa cartella): qui 410. Restano le letture.
- GET /fatture/pdf-esteri/autofatture: autofatture estere, con o senza PDF già allegato.
- GET /fatture/pdf-esteri/storico: PDF caricati, dal più recente, con l'autofattura a cui sono allegati (v4.61.0).
- GET /fatture/pdf-esteri/{id}/file (nel browser).
`pdf_esteri_di()` serve a `GET /fatture/{id}` e `/fatture/{id}/documento` (tesoreria_fatture.py).
"""


from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.revenue import User
from app.models.tesoreria import TesoreriaFattura, TesoreriaFatturaPdf
from app.routers.tesoreria_shared import (
    URL_CASH_FLOW_V5, chiudi_rotte, esiste_file, euro, file_salvato, nome_sicuro, puo_vedere,
)
from app.services.tesoreria_fatture_pdf import TIPI_ESTERI

router = APIRouter()

MAX_FILE = 200


def _autofatture(db: Session) -> list:
    return (db.query(TesoreriaFattura).filter(TesoreriaFattura.tipo_documento.in_(TIPI_ESTERI))
            .order_by(TesoreriaFattura.data_documento.desc(), TesoreriaFattura.id.desc()).all())


def _fattura_json(f: TesoreriaFattura) -> dict:
    return {"fattura_id": f.id, "fornitore": f.cedente_denominazione, "numero": f.numero,
            "data": f.data_documento.isoformat(), "imponibile": euro(f.imponibile), "totale": euro(f.totale),
            "collegate": f.fatture_collegate or []}


def pdf_esteri_di(db: Session, fattura_id: int) -> list:
    return [{"id": p.id, "nome": p.nome_file, "dimensione": p.dimensione, "abbinamento": p.abbinamento}
            for p in db.query(TesoreriaFatturaPdf).filter_by(fattura_id=fattura_id).order_by(TesoreriaFatturaPdf.id)]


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


@router.get("/fatture/pdf-esteri/{pdf_id}/file")
def file_pdf_estero(pdf_id: int, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    r = db.get(TesoreriaFatturaPdf, pdf_id)
    if not r or not esiste_file(r.percorso):
        raise HTTPException(404, "PDF non disponibile")
    return Response(file_salvato(r.percorso).read_bytes(), media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{nome_sicuro(r.nome_file)}"', "X-Content-Type-Options": "nosniff"})


# ── Scritture passate a HotelOS v5 (410 con il rimando) ─────────────────────────

chiudi_rotte(router, f"I PDF delle fatture estere si caricano, si abbinano e si tolgono in HotelOS v5: {URL_CASH_FLOW_V5}/pdf-esteri", (
    ("POST", "/fatture/pdf-esteri"), ("POST", "/fatture/pdf-esteri/assegna"),
    ("POST", "/fatture/{fattura_id}/pdf-estero"), ("DELETE", "/fatture/pdf-esteri/{pdf_id}"),
))
