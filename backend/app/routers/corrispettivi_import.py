"""Sotto-router Corrispettivi — import file Excel (listaConti.xlsx da Welcome PMS).

Endpoint (montati sotto /corrispettivi dall'aggregatore corrispettivi.py):
  POST   /import                → upload file Excel (on_conflict: salta|aggiorna)
  GET    /import/storico        → storico sessioni import
  DELETE /import/{id}           → elimina import e documenti collegati
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.auth import richiedi_utente_attivo
from app.models.corrispettivi import CorrispettiviImport
from app.routers.corrispettivi_shared import MESSAGGIO_CORRISPETTIVI_V5

router = APIRouter()


def _fmt_import(imp: CorrispettiviImport) -> dict:
    return {
        'id': imp.id,
        'nome_file': imp.nome_file,
        'data_da': imp.data_da.isoformat() if imp.data_da else None,
        'data_a': imp.data_a.isoformat() if imp.data_a else None,
        'tipo_import': imp.tipo_import,
        'strutture_presenti': imp.strutture_presenti or [],
        'n_scontrini': imp.n_scontrini,
        'n_fatture': imp.n_fatture,
        'n_esclusi': imp.n_esclusi,
        'is_test': imp.is_test,
        'created_at': imp.created_at.isoformat() if imp.created_at else None,
    }


@router.post("/import")
def importa_excel():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.get("/import/storico")
def storico_import(
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
    _=Depends(richiedi_utente_attivo),
):
    imports = (
        db.query(CorrispettiviImport)
        .filter(CorrispettiviImport.is_test == is_test)
        .order_by(CorrispettiviImport.created_at.desc())
        .all()
    )
    return [_fmt_import(i) for i in imports]


@router.delete("/import/{import_id}")
def elimina_import():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


