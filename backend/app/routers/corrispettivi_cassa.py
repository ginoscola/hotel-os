"""Sotto-router Corrispettivi — Cassa contante reale di gruppo (corrfix005_2026).

Endpoint (montati sotto /corrispettivi dall'aggregatore corrispettivi.py):
  GET    /cassa/movimenti        → elenco movimenti (saldo iniziale / versamenti / rettifiche)
  POST   /cassa/movimenti        → 410: si fa in HotelOS v5
  PUT    /cassa/movimenti/{id}   → 410: si fa in HotelOS v5
  DELETE /cassa/movimenti/{id}   → 410: si fa in HotelOS v5
  GET    /cassa/riepilogo        → saldo progressivo per mese + saldo corrente

Cassa reale = saldo_iniziale + Σ contante incassato − Σ versamenti + Σ rettifiche.
Il "contante incassato" per mese è la riga 'Contante' di `report_tipo_incasso` (nessuna
riaggregazione: resta allineato alla tab Tipo Incasso, MMS/BON e pregresso inclusi).
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.auth import richiedi_utente_attivo
from app.models.corrispettivi import CassaMovimento
from app.routers.corrispettivi_shared import MESSAGGIO_CORRISPETTIVI_V5, _to_float
from app.routers.corrispettivi_report import report_tipo_incasso
from app.utils.locale_it import MESI_IT

router = APIRouter()


def _fmt_movimento(m: CassaMovimento) -> dict:
    return {
        'id': m.id,
        'tipo': m.tipo,
        'data': m.data.isoformat(),
        'importo': _to_float(m.importo),
        'note': m.note,
        'is_test': m.is_test,
        'updated_at': m.updated_at.isoformat() if m.updated_at else None,
    }


@router.get("/cassa/movimenti")
def lista_movimenti(
    anno: int = Query(None, ge=2020, le=2035),
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
    _=Depends(richiedi_utente_attivo),
):
    q = db.query(CassaMovimento).filter(CassaMovimento.is_test == is_test)
    if anno:
        q = q.filter(func.extract('year', CassaMovimento.data) == anno)
    # Dal più recente al più vecchio (il frontend riordina comunque, questo è per coerenza).
    movimenti = q.order_by(CassaMovimento.data.desc(), CassaMovimento.id.desc()).all()
    return [_fmt_movimento(m) for m in movimenti]


@router.post("/cassa/movimenti")
def crea_movimento():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.put("/cassa/movimenti/{mov_id}")
def modifica_movimento():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.delete("/cassa/movimenti/{mov_id}")
def elimina_movimento():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.get("/cassa/riepilogo")
def riepilogo_cassa(
    anno: int = Query(..., ge=2020, le=2035),
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
    _=Depends(richiedi_utente_attivo),
):
    """Saldo progressivo della cassa contante di gruppo per l'anno richiesto."""
    ti = report_tipo_incasso(anno=anno, is_test=is_test, db=db, _=None)
    contante_mese = {int(k): float(v) for k, v in (ti.get('per_tipo', {}).get('Contante') or {}).items()}

    movimenti = (
        db.query(CassaMovimento)
        .filter(CassaMovimento.is_test == is_test)
        .order_by(CassaMovimento.data.asc(), CassaMovimento.id.asc())
        .all()
    )

    # Saldo iniziale = il più recente con data <= 31/12 dell'anno richiesto.
    saldi = [m for m in movimenti if m.tipo == 'saldo_iniziale' and m.data.year <= anno]
    saldo_row = max(saldi, key=lambda m: m.data) if saldi else None
    saldo_iniziale = _to_float(saldo_row.importo) if saldo_row else 0.0
    # Da quale mese dell'anno far partire il conteggio (se il saldo è di un anno prima, da gennaio).
    mese_da = saldo_row.data.month if (saldo_row and saldo_row.data.year == anno) else 1

    vers_mese: dict = {}
    rett_mese: dict = {}
    for m in movimenti:
        if m.data.year != anno or m.data.month < mese_da:
            continue
        if m.tipo == 'versamento':
            vers_mese[m.data.month] = round(vers_mese.get(m.data.month, 0.0) + _to_float(m.importo), 2)
        elif m.tipo == 'rettifica':
            rett_mese[m.data.month] = round(rett_mese.get(m.data.month, 0.0) + _to_float(m.importo), 2)

    mesi_attivi = sorted(
        x for x in set(contante_mese) | set(vers_mese) | set(rett_mese) if x >= mese_da
    )

    saldo = saldo_iniziale
    mesi_out = []
    tot_c = tot_v = tot_r = 0.0
    for mm in mesi_attivi:
        c = round(contante_mese.get(mm, 0.0), 2)
        v = round(vers_mese.get(mm, 0.0), 2)
        r = round(rett_mese.get(mm, 0.0), 2)
        saldo = round(saldo + c - v + r, 2)
        tot_c = round(tot_c + c, 2)
        tot_v = round(tot_v + v, 2)
        tot_r = round(tot_r + r, 2)
        mesi_out.append({
            'mese': mm, 'nome_mese': MESI_IT[mm - 1],
            'contante_incassato': c, 'versamenti': v, 'rettifiche': r,
            'saldo_fine_mese': saldo,
        })

    return {
        'anno': anno,
        'saldo_iniziale': (
            {'importo': saldo_iniziale, 'data': saldo_row.data.isoformat(), 'id': saldo_row.id}
            if saldo_row else None
        ),
        'mesi': mesi_out,
        'totali': {'contante_incassato': tot_c, 'versamenti': tot_v, 'rettifiche': tot_r},
        'saldo_corrente': saldo,
    }
