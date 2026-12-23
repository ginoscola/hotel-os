"""Parametri e correttivi della previsione pickup usata dalla proiezione fine stagione del Budget.

Prefix separato da /budget per non collidere con le rotte /budget/{hotel_code}/{season_year}.

Endpoint:
  GET /budget-previsione/parametri             → valori correnti + default
  PUT /budget-previsione/parametri, PUT /budget-previsione/correttivi → 410: le scritture sono passate a
                                                 HotelOS v5 il 23/12/2026
  GET /budget-previsione/correttivi?anno=      → griglia hotel × mesi di stagione
  GET /budget-previsione/controllo?anno=       → per hotel: precisione a ritroso sulle settimane
                                                 chiuse + correttivo suggerito + ritmo vs anno prec.
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import get_db
from app.models.revenue import BudgetPrevisioneCorrettivo, Hotel, HotelSeason
from app.routers.budget import MESSAGGIO_BUDGET_V5
from app.services.pickup_forecast import (
    ANTICIPI_CONTROLLO, MIN_SETTIMANE_SUGGERIMENTO, PARAMETRI_ALGORITMO,
    PARAMETRI_DEFAULT, controllo_previsione, leggi_correttivi, leggi_parametri,
)


router = APIRouter(prefix="/budget-previsione", tags=["budget"])


@router.get("/parametri")
def get_parametri(db: Session = Depends(get_db), _=Depends(richiedi_utente_attivo)):
    return {
        'valori': leggi_parametri(db),
        'default': {k: PARAMETRI_DEFAULT[k] for k in PARAMETRI_ALGORITMO},
    }


@router.put("/parametri")
def put_parametri(_=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


def _mesi_stagione(stagioni: list[HotelSeason]) -> list[int]:
    mesi = set()
    for s in stagioni:
        d = s.open_date.replace(day=1)
        while d <= s.close_date:
            mesi.add(d.month)
            d = (d + timedelta(days=32)).replace(day=1)
    return sorted(mesi) or [5, 6, 7, 8, 9]


def _hotel_stagione(db: Session, anno: int) -> tuple[list[Hotel], list[HotelSeason]]:
    """Hotel con una stagione nell'anno (tutti, se nessuna stagione è configurata)."""
    stagioni = db.query(HotelSeason).filter(HotelSeason.season_year == anno).all()
    hotel_ids = {s.hotel_id for s in stagioni}
    hotels = db.query(Hotel).order_by(Hotel.code).all()
    if hotel_ids:
        hotels = [h for h in hotels if h.id in hotel_ids]
    return hotels, stagioni


@router.get("/controllo")
def get_controllo(anno: int = Query(...), db: Session = Depends(get_db), _=Depends(richiedi_utente_attivo)):
    hotels, _stagioni = _hotel_stagione(db, anno)
    parametri = leggi_parametri(db)
    risultati = []
    for h in hotels:
        c = controllo_previsione(db, h.code, anno, parametri=parametri)
        risultati.append({
            'hotel_code': h.code,
            'hotel_name': h.name,
            'correttivo_stagione': leggi_correttivi(db, h.code, anno).get(None),
            **c,
            'snapshot': c['snapshot'].isoformat() if c['snapshot'] else None,
            'snapshot_anno_prec': c['snapshot_anno_prec'].isoformat() if c.get('snapshot_anno_prec') else None,
        })
    return {
        'anno': anno,
        'anticipi_giorni': list(ANTICIPI_CONTROLLO),
        'min_settimane_suggerimento': MIN_SETTIMANE_SUGGERIMENTO,
        'hotel': risultati,
    }


@router.get("/correttivi")
def get_correttivi(anno: int = Query(...), db: Session = Depends(get_db), _=Depends(richiedi_utente_attivo)):
    hotels, stagioni = _hotel_stagione(db, anno)
    righe = db.query(BudgetPrevisioneCorrettivo).filter(BudgetPrevisioneCorrettivo.season_year == anno).all()
    return {
        'anno': anno,
        'hotel': [{'code': h.code, 'name': h.name} for h in hotels],
        'mesi': _mesi_stagione(stagioni),
        'righe': [{
            'hotel_code': r.hotel_code, 'mese': r.mese,
            'correttivo_pct': float(r.correttivo_pct), 'note': r.note,
            'updated_at': r.updated_at.isoformat() if r.updated_at else None,
        } for r in righe],
    }



@router.put("/correttivi")
def put_correttivo(_=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)
