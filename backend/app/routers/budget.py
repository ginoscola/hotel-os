"""Endpoint per la gestione del budget settimanale per hotel.

Struttura endpoint (lettura):
    GET  /budget/{hotel_code}/{season_year}               → lista budget
    GET  /budget/{hotel_code}/{season_year}/{week_start}  → singola settimana
    GET  /budget/{hotel_code}/{season_year}/versions      → versioni disponibili
    GET  /budget/{hotel_code}/{season_year}/confronto     → actual vs budget settimanale
    GET  /budget/{hotel_code}/{season_year}/confronto/mensile  → confronto aggregato per mese
    GET  /budget/{hotel_code}/{season_year}/proiezione    → proiezione fine stagione
    GET  /budget/{hotel_code}/{season_year}/export        → export tab Inserimento (xlsx reimportabile in v5)
    GET  /budget/gruppo/{season_year}/confronto           → confronto gruppo
    GET  /budget/gruppo/{season_year}/proiezione          → proiezione gruppo
Scritture (PUT settimana, POST legacy, bulk, version, import-excel, precompila-anno-precedente) → 410:
passate a HotelOS v5 il 23/12/2026.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query
from openpyxl.styles import Font
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import get_db
from app.models.revenue import BudgetEntry, DailyRevenue, Hotel, HotelSeason
from app.services.budget_calculator import KPIBudget, calcola_kpi_budget, calcola_mese_contabile
from app.services.budget_ristoranti import riepilogo_gruppo as riepilogo_ristoranti_gruppo
from app.services.pickup_forecast import parametri_hotel, previsione_stagione
from app.services.weekly_aggregator import settimana_di
from app.routers.export import (
    _FMT_INT, _costruisci_pdf, _pv, _risposta, _scrivi_intestazione, _to_buf,
)
from app.utils.locale_it import MESI_IT

# Le scritture del Budget sono passate a HotelOS v5 il 23/12/2026 (un modulo, un proprietario): gli indirizzi di
# scrittura (anche di /budget-ristoranti e /budget-previsione) rispondono 410 con il rimando, le letture restano.
# `_calcola_e_salva()` resta per i test che caricano dati; il resto della logica è in v5 (`app/modules/budget/`).
URL_BUDGET_V5 = "https://hotelos5.kmdimare-hub.com/m/budget"
MESSAGGIO_BUDGET_V5 = f"Il Budget si modifica in HotelOS v5: {URL_BUDGET_V5}"

router = APIRouter(prefix="/budget", tags=["budget"], dependencies=[Depends(richiedi_utente_attivo)])


# ---------------------------------------------------------------------------
# Schemi Pydantic
# ---------------------------------------------------------------------------


class BudgetSettimanaOutput(BaseModel):
    id: int
    hotel_id: Optional[int]
    season_year: int
    week_start: date
    version: str
    # Input manuali
    occupancy: Optional[float]            # % 0-100 (input)
    adr: Optional[float]
    adr_fnb: Optional[float]              # € per camera venduta (input)
    adr_extra: Optional[float]            # € per camera venduta (input)
    # Derivati
    camere_vendute: Optional[int]         # derivato da occupancy × rooms_available
    rooms_available: Optional[int]
    # Revenue
    revenue_rooms: Optional[float]
    revenue_fnb: Optional[float]
    revenue_extra: Optional[float]
    revenue_total: Optional[float]
    # KPI derivati
    revpar: Optional[float]
    trevpar: Optional[float]
    rmc: Optional[float]
    inc_rooms: Optional[float]
    inc_fnb: Optional[float]
    inc_extra: Optional[float]
    # Mese contabile
    mese_contabile: Optional[int]
    anno_contabile: Optional[int]
    notes: Optional[str]

    model_config = {"from_attributes": True}



# ---------------------------------------------------------------------------
# Helper interni
# ---------------------------------------------------------------------------

def _hotel_o_404(hotel_code: str, db: Session) -> Hotel:
    h = db.query(Hotel).filter(Hotel.code == hotel_code.upper()).first()
    if not h:
        raise HTTPException(status_code=404,
                            detail=f"Hotel '{hotel_code}' non trovato nel database")
    return h


def _dec(v) -> Optional[float]:
    """Decimal → float per la serializzazione JSON."""
    return float(v) if isinstance(v, Decimal) else v


def _rooms_available_settimana(hotel: Hotel, season_year: int, week_start: date, db: Session) -> Optional[int]:
    """Calcola le camere disponibili per una settimana (total_rooms × giorni nella stagione)."""
    stagione = (
        db.query(HotelSeason)
        .filter(HotelSeason.hotel_id == hotel.id, HotelSeason.season_year == season_year)
        .first()
    )
    if not stagione:
        return hotel.default_rooms * 7

    week_end = week_start + timedelta(days=6)
    # Giorni dell'hotel aperti in questa settimana
    giorni = 0
    giorno = week_start
    while giorno <= week_end:
        if stagione.open_date <= giorno <= stagione.close_date:
            giorni += 1
        giorno += timedelta(days=1)
    return stagione.total_rooms * giorni if giorni > 0 else None


def _row_to_output(row: BudgetEntry) -> BudgetSettimanaOutput:
    return BudgetSettimanaOutput(
        id=row.id,
        hotel_id=row.hotel_id,
        season_year=row.season_year,
        week_start=row.week_start,
        version=row.version,
        camere_vendute=row.rooms_sold_budget,
        adr=_dec(row.adr_budget),
        adr_fnb=_dec(row.adr_fnb_budget),
        adr_extra=_dec(row.adr_extra_budget),
        rooms_available=row.rooms_available_budget,
        revenue_rooms=_dec(row.revenue_rooms_budget),
        revenue_fnb=_dec(row.revenue_fnb_budget),
        revenue_extra=_dec(row.revenue_extra_budget),
        revenue_total=_dec(row.revenue_total_budget),
        occupancy=_dec(row.occupancy_budget),
        revpar=_dec(row.revpar_budget),
        trevpar=_dec(row.trevpar_budget),
        rmc=_dec(row.rmc_budget),
        inc_rooms=_dec(row.inc_rooms_budget),
        inc_fnb=_dec(row.inc_fnb_budget),
        inc_extra=_dec(row.inc_extra_budget),
        mese_contabile=row.mese_contabile,
        anno_contabile=row.anno_contabile,
        notes=row.notes,
    )


def _calcola_e_salva(
    hotel: Hotel,
    season_year: int,
    week_start: date,
    occupancy: Optional[float],
    adr: Optional[float],
    adr_fnb: Optional[float],
    adr_extra: Optional[float],
    version: str,
    notes: Optional[str],
    updated_by_id: Optional[int],
    db: Session,
) -> BudgetEntry:
    """Upsert con calcolo KPI automatico.

    occupancy è il % di occupazione (0-100) — input principale.
    adr_fnb e adr_extra sono € per camera venduta (input diretti).
    Le camere vendute vengono derivate: round(occupancy/100 × rooms_available).
    """
    week_end = week_start + timedelta(days=6)
    rooms_available = _rooms_available_settimana(hotel, season_year, week_start, db)
    mese, anno = calcola_mese_contabile(week_start, week_end)

    kpi: KPIBudget = calcola_kpi_budget(
        occupancy_pct=occupancy,
        adr=adr,
        adr_fnb=adr_fnb,
        adr_extra=adr_extra,
        rooms_available=rooms_available,
    )

    valori = dict(
        hotel_id=hotel.id,
        season_year=season_year,
        week_start=week_start,
        version=version,
        rooms_sold_budget=kpi.rooms_sold,         # derivato da occupancy
        adr_budget=adr,
        adr_fnb_budget=adr_fnb,
        adr_extra_budget=adr_extra,
        rooms_available_budget=rooms_available,
        revenue_rooms_budget=kpi.revenue_rooms,
        revenue_fnb_budget=kpi.revenue_fnb,
        revenue_extra_budget=kpi.revenue_extra,
        revenue_total_budget=kpi.revenue_total,
        occupancy_budget=kpi.occupancy,           # input, salvato invariato
        revpar_budget=kpi.revpar,
        trevpar_budget=kpi.trevpar,
        rmc_budget=kpi.rmc,
        inc_rooms_budget=kpi.inc_rooms,
        inc_fnb_budget=kpi.inc_fnb,
        inc_extra_budget=kpi.inc_extra,
        mese_contabile=mese,
        anno_contabile=anno,
        notes=notes,
        updated_by=updated_by_id,
    )

    set_vals = {k: v for k, v in valori.items()
                if k not in ('hotel_id', 'season_year', 'week_start', 'version')}

    stmt = (
        pg_insert(BudgetEntry)
        .values(**valori)
        .on_conflict_do_update(
            constraint='uq_budget_hotel_settimana',
            set_=set_vals,
        )
        .returning(BudgetEntry.id)
    )
    result = db.execute(stmt)
    db.commit()
    new_id = result.scalar()
    return db.query(BudgetEntry).filter(BudgetEntry.id == new_id).first()


def _actual_settimanale(hotel: Hotel, season_year: int, version: str, db: Session, week_da=None, week_a=None) -> dict:
    """
    Calcola i KPI actual da daily_revenue aggregati per settimana commerciale.
    Restituisce dict: week_start → dict KPI.
    """
    q = (
        db.query(DailyRevenue)
        .filter(
            # hotel_code, non hotel_id: l'upload non valorizzava hotel_id (righe dal 15/06/2026 a NULL)
            DailyRevenue.hotel_code == hotel.code,
            DailyRevenue.is_test == False,  # noqa: E712
        )
        .order_by(DailyRevenue.data)
    )
    if week_da:
        q = q.filter(DailyRevenue.data >= week_da)
    if week_a:
        q = q.filter(DailyRevenue.data <= week_a + timedelta(days=6))

    # Usa solo la snapshot più recente per ogni data
    per_data: dict[date, DailyRevenue] = {}
    for r in q.all():
        prev = per_data.get(r.data)
        if prev is None or (r.snapshot_date or date.min) > (prev.snapshot_date or date.min):
            per_data[r.data] = r

    # Aggrega per settimana
    per_settimana: dict[date, dict] = defaultdict(lambda: {
        'rooms_sold': 0, 'rooms_available': 0,
        'revenue_rooms': 0.0, 'revenue_fnb': 0.0,
        'revenue_extra': 0.0, 'revenue_total': 0.0,
        'giorni': 0,
    })
    for giorno, row in per_data.items():
        ws = settimana_di(giorno)
        s = per_settimana[ws]
        s['rooms_sold']     += row.rooms_sold
        s['rooms_available'] += row.rooms_available
        s['revenue_rooms']  += row.revenue_rooms
        s['revenue_fnb']    += row.revenue_fnb
        s['revenue_extra']  += row.revenue_extra
        s['revenue_total']  += row.revenue_total
        s['giorni']         += 1

    def _kpi(s):
        rs = s['rooms_sold']
        ra = s['rooms_available']
        rt = s['revenue_total']
        rr = s['revenue_rooms']
        def sd(n, d): return n / d if d else None
        return {
            'rooms_sold': rs, 'rooms_available': ra,
            'revenue_rooms': rr, 'revenue_fnb': s['revenue_fnb'],
            'revenue_extra': s['revenue_extra'], 'revenue_total': rt,
            'giorni': s['giorni'],
            'occupancy': sd(rs * 100, ra),
            'adr': sd(rr, rs),
            'revpar': sd(rr, ra),
            'trevpar': sd(rt, ra),
            'rmc': sd(rt, rs),
            'inc_rooms': sd(rr * 100, rt),
            'inc_fnb': sd(s['revenue_fnb'] * 100, rt),
            'inc_extra': sd(s['revenue_extra'] * 100, rt),
        }

    return {ws: _kpi(s) for ws, s in per_settimana.items()}


def _scostamento(budget: dict, actual: dict) -> dict:
    """Calcola scostamento assoluto e percentuale tra actual e budget."""
    campi = ['rooms_sold', 'revenue_rooms', 'revenue_fnb', 'revenue_extra',
             'revenue_total', 'occupancy', 'adr', 'revpar', 'trevpar', 'rmc']
    assoluto = {}
    percentuale = {}
    for k in campi:
        b = budget.get(k)
        a = actual.get(k)
        if b is not None and a is not None:
            assoluto[k] = a - b
            percentuale[k] = (a - b) / b * 100 if b != 0 else None
        else:
            assoluto[k] = None
            percentuale[k] = None
    sopra = (actual.get('revenue_total') or 0) >= (budget.get('revenue_total') or 0)
    return {'assoluto': assoluto, 'percentuale': percentuale, 'sopra_budget': sopra}


def _entry_to_budget_dict(e: BudgetEntry) -> dict:
    return {
        'rooms_sold': e.rooms_sold_budget,
        'rooms_available': e.rooms_available_budget,
        'revenue_rooms': _dec(e.revenue_rooms_budget),
        'revenue_fnb': _dec(e.revenue_fnb_budget),
        'revenue_extra': _dec(e.revenue_extra_budget),
        'revenue_total': _dec(e.revenue_total_budget),
        'occupancy': _dec(e.occupancy_budget),
        'adr': _dec(e.adr_budget),
        'adr_fnb': _dec(e.adr_fnb_budget),
        'adr_extra': _dec(e.adr_extra_budget),
        'revpar': _dec(e.revpar_budget),
        'trevpar': _dec(e.trevpar_budget),
        'rmc': _dec(e.rmc_budget),
        'inc_rooms': _dec(e.inc_rooms_budget),
        'inc_fnb': _dec(e.inc_fnb_budget),
        'inc_extra': _dec(e.inc_extra_budget),
    }



# ---------------------------------------------------------------------------
# ENDPOINT GRUPPO — deve stare PRIMA di /{hotel_code} per evitare conflitti
# ---------------------------------------------------------------------------

def _confronto_gruppo_dati(season_year: int, version: str, db: Session) -> list[dict]:
    """Confronto actual vs budget per tutti gli hotel del gruppo — un dict per hotel con
    almeno una settimana di budget. Estratta da confronto_gruppo() per essere riusata anche
    dal cruscotto Home (blocco 'vs budget'), stessa logica, nessuna duplicazione."""
    hotels = db.query(Hotel).all()
    risultato = []
    for hotel in hotels:
        entries = (
            db.query(BudgetEntry)
            .filter(
                BudgetEntry.hotel_id == hotel.id,
                BudgetEntry.season_year == season_year,
                BudgetEntry.version == version,
            )
            .order_by(BudgetEntry.week_start)
            .all()
        )
        if not entries:
            continue
        actual_map = _actual_settimanale(hotel, season_year, version, db)
        budget_tot = {'revenue_total': 0.0, 'rooms_sold': 0, 'rooms_available': 0,
                      'revenue_rooms': 0.0, 'revenue_fnb': 0.0, 'revenue_extra': 0.0}
        actual_tot = {k: 0.0 for k in budget_tot}
        n_sett_ok = 0
        for e in entries:
            b = _entry_to_budget_dict(e)
            a = actual_map.get(e.week_start)
            for k in budget_tot:
                budget_tot[k] = (budget_tot[k] or 0) + (b.get(k) or 0)
                if a:
                    actual_tot[k] = (actual_tot[k] or 0) + (a.get(k) or 0)
                    n_sett_ok += 1

        def sd(n, d): return n / d if d else None
        risultato.append({
            'hotel_code': hotel.code,
            'hotel_name': hotel.name,
            'n_settimane_budget': len(entries),
            'n_settimane_actual': n_sett_ok // max(len(entries), 1),
            'budget': budget_tot,
            'actual': actual_tot,
            'scostamento_revenue': (actual_tot['revenue_total'] - budget_tot['revenue_total'])
                                    if budget_tot['revenue_total'] else None,
            'scostamento_pct': sd(
                (actual_tot['revenue_total'] - budget_tot['revenue_total']),
                budget_tot['revenue_total'],
            ),
        })
    return risultato


@router.get("/gruppo/{season_year}/confronto")
def confronto_gruppo(
    season_year: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """Confronto actual vs budget per tutti gli hotel del gruppo + ristoranti (solo qui: la Home usa
    _confronto_gruppo_dati e resta sugli hotel)."""
    return {'season_year': season_year, 'version': version,
            'hotel': _confronto_gruppo_dati(season_year, version, db),
            'ristoranti': riepilogo_ristoranti_gruppo(season_year, version, db)}


@router.get("/gruppo/{season_year}/proiezione")
def proiezione_gruppo(
    season_year: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """Proiezione fine stagione per il gruppo (stessa logica per hotel di /{hotel}/proiezione)."""
    risultati_hotel = []
    for hotel in db.query(Hotel).order_by(Hotel.code).all():
        p = _proiezione_hotel(hotel, season_year, version, db)
        if p is None:
            continue
        bud = p['stagione_budget_totale']['revenue_total']
        proj = p['stagione_proiezione']['revenue_total']
        risultati_hotel.append({
            'hotel_code': hotel.code,
            'hotel_name': hotel.name,
            'budget_totale': bud,
            'proiezione': proj,
            'otb': p['stagione_otb']['revenue_total'],
            'scostamento': proj - bud,
            'scostamento_pct': (proj - bud) / bud if bud else None,
            'settimane_completate': p['settimane_completate'],
            'settimane_totali': p['settimane_totali'],
            'snapshot_otb': p['snapshot_otb'],
        })

    return {
        'season_year': season_year,
        'version': version,
        'hotel': risultati_hotel,
        'budget_gruppo_revenue': sum(h['budget_totale'] for h in risultati_hotel),
        'proiezione_gruppo_revenue': sum(h['proiezione'] for h in risultati_hotel),
    }


# ---------------------------------------------------------------------------
# ENDPOINT HOTEL
# ---------------------------------------------------------------------------

@router.put("/{hotel_code}/{season_year}/{week_start}")
def salva_settimana(hotel_code: str, season_year: int, week_start: date, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.post("/{hotel_code}/{season_year}/bulk")
def salva_bulk(hotel_code: str, season_year: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.get("/{hotel_code}/{season_year}/versions")
def lista_versioni(
    hotel_code: str,
    season_year: int,
    db: Session = Depends(get_db),
):
    """Lista versioni disponibili per hotel e anno."""
    hotel = _hotel_o_404(hotel_code, db)
    rows = (
        db.query(BudgetEntry.version)
        .filter(BudgetEntry.hotel_id == hotel.id, BudgetEntry.season_year == season_year)
        .distinct()
        .all()
    )
    return {'versions': sorted(r.version for r in rows)}


@router.post("/{hotel_code}/{season_year}/version")
def crea_versione(hotel_code: str, season_year: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.get("/{hotel_code}/{season_year}/confronto")
def confronto_actual_budget(
    hotel_code: str,
    season_year: int,
    version: str = Query('v1'),
    week_da: Optional[date] = Query(None),
    week_a: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    """Confronto actual vs budget settimana per settimana."""
    hotel = _hotel_o_404(hotel_code, db)

    q = (
        db.query(BudgetEntry)
        .filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.version == version,
        )
        .order_by(BudgetEntry.week_start)
    )
    if week_da:
        q = q.filter(BudgetEntry.week_start >= week_da)
    if week_a:
        q = q.filter(BudgetEntry.week_start <= week_a)
    entries = q.all()

    actual_map = _actual_settimanale(hotel, season_year, version, db, week_da, week_a)

    risultato = []
    for e in entries:
        b = _entry_to_budget_dict(e)
        a = actual_map.get(e.week_start)
        mese, anno = calcola_mese_contabile(e.week_start, e.week_start + timedelta(days=6))
        risultato.append({
            'week_start': e.week_start.isoformat(),
            'week_end': (e.week_start + timedelta(days=6)).isoformat(),
            'mese_contabile': e.mese_contabile or mese,
            'anno_contabile': e.anno_contabile or anno,
            'budget': b,
            'actual': a,
            'scostamento': _scostamento(b, a) if a else None,
            'dati_disponibili': a is not None,
        })

    # Totali
    budget_tot = {k: sum((r['budget'].get(k) or 0) for r in risultato) for k in
                  ['rooms_sold', 'revenue_rooms', 'revenue_fnb', 'revenue_extra', 'revenue_total']}
    actual_tot = {k: sum((r['actual'].get(k) or 0) for r in risultato if r['actual'])
                  for k in budget_tot}

    return {
        'hotel_code': hotel.code,
        'season_year': season_year,
        'version': version,
        'settimane': risultato,
        'totali_budget': budget_tot,
        'totali_actual': actual_tot,
        'scostamento_totale': _scostamento(budget_tot, actual_tot),
    }


@router.get("/{hotel_code}/{season_year}/confronto/mensile")
def confronto_mensile(
    hotel_code: str,
    season_year: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """Confronto actual vs budget aggregato per mese contabile."""
    hotel = _hotel_o_404(hotel_code, db)
    entries = (
        db.query(BudgetEntry)
        .filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.version == version,
        )
        .order_by(BudgetEntry.week_start)
        .all()
    )
    actual_map = _actual_settimanale(hotel, season_year, version, db)

    campi = ['rooms_sold', 'revenue_rooms', 'revenue_fnb', 'revenue_extra', 'revenue_total']
    mesi: dict[tuple, dict] = defaultdict(lambda: {
        'budget': {k: 0.0 for k in campi},
        'actual': {k: 0.0 for k in campi},
        'n_settimane': 0,
        'n_actual': 0,
    })

    for e in entries:
        chiave = (e.anno_contabile or 0, e.mese_contabile or 0)
        m = mesi[chiave]
        b = _entry_to_budget_dict(e)
        a = actual_map.get(e.week_start)
        for k in campi:
            m['budget'][k] += b.get(k) or 0
            if a:
                m['actual'][k] += a.get(k) or 0
        m['n_settimane'] += 1
        if a:
            m['n_actual'] += 1

    from app.utils.locale_it import MESI_IT
    risultato = []
    for (anno, mese), dati in sorted(mesi.items()):
        label = f"{MESI_IT[mese - 1]} {anno}" if 1 <= mese <= 12 else f"{mese}/{anno}"
        risultato.append({
            'mese_contabile': mese,
            'anno_contabile': anno,
            'label': label,
            'n_settimane': dati['n_settimane'],
            'n_actual': dati['n_actual'],
            'budget': dati['budget'],
            'actual': dati['actual'],
            'scostamento': _scostamento(dati['budget'], dati['actual'])
                           if dati['n_actual'] > 0 else None,
        })

    return {
        'hotel_code': hotel.code,
        'season_year': season_year,
        'version': version,
        'mesi': risultato,
    }


def ricavi_budget_anno(db: Session, anno: int, version: str = "v1") -> Decimal:
    """Ricavi totali a budget degli hotel, usato dalla previsione di cassa della Tesoreria."""
    return db.query(func.coalesce(func.sum(BudgetEntry.revenue_total_budget), 0)).filter(
        BudgetEntry.season_year == anno, BudgetEntry.version == version).scalar()


def ricavi_consuntivo_anno(db: Session, anno: int) -> Decimal:
    """Ricavi totali degli hotel dell'anno, snapshot più recente per ogni data."""
    ultimi = db.query(DailyRevenue.revenue_total).distinct(DailyRevenue.hotel_code, DailyRevenue.data).filter(
        DailyRevenue.data >= date(anno, 1, 1), DailyRevenue.data <= date(anno, 12, 31),
    ).order_by(DailyRevenue.hotel_code, DailyRevenue.data, DailyRevenue.snapshot_date.desc()).all()
    return sum((Decimal(str(r[0] or 0)) for r in ultimi), Decimal(0))


def _proiezione_hotel(hotel: Hotel, season_year: int, version: str, db: Session,
                      oggi: Optional[date] = None) -> Optional[dict]:
    """
    Proiezione fine stagione di un hotel, una riga per settimana di budget:
    consuntivo per le settimane chiuse, previsione pickup (services/pickup_forecast.py) per quelle
    in corso/future, budget dove non c'è né OTB né storico. None se non c'è budget.
    """
    entries = (
        db.query(BudgetEntry)
        .filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.version == version,
        )
        .order_by(BudgetEntry.week_start)
        .all()
    )
    if not entries:
        return None

    parametri = parametri_hotel(db, hotel.code, season_year)
    prev = previsione_stagione(db, hotel.code, season_year, [e.week_start for e in entries],
                               oggi=oggi, parametri=parametri)

    campi = ['rooms_sold', 'rooms_available', 'revenue_rooms', 'revenue_fnb',
             'revenue_extra', 'revenue_total']
    bud_tot  = {k: 0.0 for k in campi}
    act_parz = {k: 0.0 for k in campi}
    otb_tot  = {k: 0.0 for k in campi}
    proj_tot = {k: 0.0 for k in campi}
    sett_completate = 0

    dettaglio = []
    for e in entries:
        b = _entry_to_budget_dict(e)
        p = prev['settimane'][e.week_start]
        tipo = p['tipo']
        if tipo == 'senza_dati':
            tipo = 'budget'
            valori = b
        else:
            valori = p['valori']
        for k in campi:
            bud_tot[k]  += b.get(k) or 0
            proj_tot[k] += valori.get(k) or 0
            otb_tot[k]  += (p['otb'] or {}).get(k) or 0
            if tipo == 'consuntivo':
                act_parz[k] += valori.get(k) or 0
        if tipo == 'consuntivo':
            sett_completate += 1
        dettaglio.append({
            'week_start': e.week_start.isoformat(),
            'week_end': (e.week_start + timedelta(days=6)).isoformat(),
            'tipo': tipo,
            'budget': b,
            'otb': p['otb'],
            'actual_o_proiezione': valori,
            'anticipo_giorni': p['anticipo_giorni'],
            'n_riferimento': p['n_riferimento'],
            'correttivo_pct': p['correttivo_pct'],
        })

    def sd(n, d): return n / d if d else None
    scost = {k: sd(proj_tot[k] - bud_tot[k], bud_tot[k]) for k in campi}
    pct_completata = sett_completate / len(entries) * 100

    scost_rev = proj_tot['revenue_total'] - bud_tot['revenue_total']
    # sd() restituisce una frazione: soglia 5% = 0.05
    if abs(sd(scost_rev, bud_tot['revenue_total']) or 0) < 0.05:
        trend = 'in_linea'
    elif scost_rev > 0:
        trend = 'sopra_budget'
    else:
        trend = 'sotto_budget'

    return {
        'hotel_code': hotel.code,
        'season_year': season_year,
        'version': version,
        'snapshot_otb': prev['snapshot'].isoformat() if prev['snapshot'] else None,
        'anni_storico': prev['anni_storico'],
        # correttivi non nulli, per mostrarli in testa alla tab (mese None = stagione)
        'correttivi': [{'mese': m, 'correttivo_pct': v}
                       for m, v in sorted(parametri['correttivi'].items(), key=lambda x: x[0] or 0) if v],
        'stagione_budget_totale': bud_tot,
        'stagione_actual_parziale': act_parz,
        'stagione_otb': otb_tot,
        'stagione_proiezione': proj_tot,
        'scostamento_proiezione': scost,
        'settimane_completate': sett_completate,
        'settimane_totali': len(entries),
        'pct_stagione_completata': round(pct_completata, 1),
        'trend': trend,
        'dettaglio': dettaglio,
    }


@router.get("/{hotel_code}/{season_year}/proiezione")
def proiezione_fine_stagione(
    hotel_code: str,
    season_year: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """
    Proiezione fine stagione: consuntivo per le settimane chiuse, previsione pickup per quelle
    in corso/future (OTB + vendite attese dallo storico degli anni precedenti), budget se mancano
    OTB o storico.
    """
    p = _proiezione_hotel(_hotel_o_404(hotel_code, db), season_year, version, db)
    if p is None:
        raise HTTPException(status_code=404, detail="Nessun budget inserito")
    return p


@router.post("/{hotel_code}/{season_year}/import-excel")
def import_excel(hotel_code: str, season_year: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.post("/{hotel_code}/{season_year}/precompila-anno-precedente")
def precompila_anno_precedente(hotel_code: str, season_year: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


# ---------------------------------------------------------------------------
# Export tab Inserimento (reimportabile da import-excel)
# ---------------------------------------------------------------------------

# Intestazioni riconosciute dall'import Excel di HotelOS v5 (stesso _MAPPING della classica): Settimana/Occupancy%/ADR/ADR F&B/
# ADR Extra/Note vengono rilette dall'import; le altre colonne sono solo informative.
_INT_EXPORT_BUDGET = [
    "Settimana", "Mese", "Cam. Disponibili", "Occupancy%", "ADR", "ADR F&B", "ADR Extra",
    "Cam. Vendute", "Inc. F&B %", "RevPAR", "TRevPAR", "Rev. Totale", "Note",
]


def _righe_export_budget(hotel: Hotel, season_year: int, version: str, db: Session) -> list:
    """Righe della tab Inserimento: tutte le settimane di stagione (anche senza budget) + TOTALE.

    Ogni riga è una lista allineata a _INT_EXPORT_BUDGET; la settimana è una date
    (sabato), la TOTALE ha 'TOTALE' al suo posto. KPI del totale sui totali, mai medie.
    """
    entries = {
        e.week_start: e for e in db.query(BudgetEntry).filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.version == version,
        )
    }
    stagione = (
        db.query(HotelSeason)
        .filter(HotelSeason.hotel_id == hotel.id, HotelSeason.season_year == season_year)
        .first()
    )
    settimane = set(entries)
    if stagione:
        ws = stagione.open_date
        while ws.weekday() != 5:  # sabato
            ws -= timedelta(days=1)
        while ws <= stagione.close_date:
            settimane.add(ws)
            ws += timedelta(days=7)

    f = lambda v: float(v) if v is not None else None  # noqa: E731
    righe = []
    t = {'ra': 0, 'rs': 0, 'rooms': 0.0, 'fnb': 0.0, 'extra': 0.0, 'tot': 0.0}
    for ws in sorted(settimane):
        e = entries.get(ws)
        mese, anno = calcola_mese_contabile(ws, ws + timedelta(days=6))
        ra = e.rooms_available_budget if e and e.rooms_available_budget is not None \
            else _rooms_available_settimana(hotel, season_year, ws, db)
        t['ra'] += ra or 0
        if e is None:
            righe.append([ws, f"{MESI_IT[mese - 1].capitalize()} {anno}", ra] + [None] * 10)
            continue
        if e.rooms_sold_budget is not None and e.revenue_total_budget is not None:
            t['rs'] += e.rooms_sold_budget
            t['rooms'] += float(e.revenue_rooms_budget)
            t['fnb'] += float(e.revenue_fnb_budget)
            t['extra'] += float(e.revenue_extra_budget)
            t['tot'] += float(e.revenue_total_budget)
        righe.append([
            ws, f"{MESI_IT[mese - 1].capitalize()} {anno}", ra,
            f(e.occupancy_budget), f(e.adr_budget), f(e.adr_fnb_budget), f(e.adr_extra_budget),
            e.rooms_sold_budget, f(e.inc_fnb_budget), f(e.revpar_budget), f(e.trevpar_budget),
            f(e.revenue_total_budget), e.notes,
        ])

    sd = lambda n, d: n / d if d else None  # noqa: E731
    righe.append([
        "TOTALE", None, t['ra'] or None,
        sd(t['rs'] * 100, t['ra']), sd(t['rooms'], t['rs']), sd(t['fnb'], t['rs']),
        sd(t['extra'], t['rs']), t['rs'] or None, sd(t['fnb'] * 100, t['tot']),
        sd(t['rooms'], t['ra']), sd(t['tot'], t['ra']), t['tot'] or None, None,
    ])
    return righe


# Formato per colonna: None = testo, 'data', 'int', 'perc', 'euro'
_FMT_COL_BUDGET = [
    'data', None, 'int', 'perc', 'euro', 'euro', 'euro', 'int', 'perc', 'euro', 'euro', 'euro', None,
]


def _xlsx_budget(righe: list) -> io.BytesIO:
    """Valori fissi per settimana/mese/camere disponibili e per i 4 input; formule Excel per
    tutto ciò che la tab calcola, così modificando un input in Excel riga e TOTALE si
    ricalcolano. L'import legge solo le colonne fisse, quindi resta reimportabile anche
    senza aprire il file (openpyxl non salva il risultato delle formule)."""
    wb = openpyxl.Workbook()
    wb.calculation.fullCalcOnLoad = True
    ws = wb.active
    ws.title = "Budget"
    _scrivi_intestazione(ws, _INT_EXPORT_BUDGET)
    fmt_excel = {'data': 'DD/MM/YYYY', 'int': _FMT_INT, 'perc': '0.00', 'euro': '#,##0.00'}
    primo, ultimo = 2, len(righe)  # righe dati: 2..ultimo (l'ultima della lista è TOTALE)
    rng = lambda c: f"{c}{primo}:{c}{ultimo}"  # noqa: E731

    for i, riga in enumerate(righe, start=2):
        if riga[0] == "TOTALE":
            # KPI sui totali, mai medie delle settimane (stessa logica della riga TOTALE a schermo).
            # SUMPRODUCT tratta come 0 le celle "" delle settimane non compilate.
            valori = {
                1: "TOTALE",
                3: f"=SUM({rng('C')})",
                4: f'=IF(C{i}=0,"",H{i}/C{i}*100)',
                5: f'=IF(H{i}=0,"",SUMPRODUCT({rng("H")},{rng("E")})/H{i})',
                6: f'=IF(H{i}=0,"",SUMPRODUCT({rng("H")},{rng("F")})/H{i})',
                7: f'=IF(H{i}=0,"",SUMPRODUCT({rng("H")},{rng("G")})/H{i})',
                8: f"=SUM({rng('H')})",
                9: f'=IF(L{i}=0,"",SUMPRODUCT({rng("H")},{rng("F")})/L{i}*100)',
                10: f'=IF(C{i}=0,"",SUMPRODUCT({rng("H")},{rng("E")})/C{i})',
                11: f'=IF(C{i}=0,"",L{i}/C{i})',
                12: f"=SUM({rng('L')})",
            }
        else:
            # Come la tab: camere vendute e KPI solo con occupazione E ADR compilati.
            # ROUND di Excel arrotonda il mezzo per eccesso, come calcola_kpi_budget().
            valori = {j: v for j, v in enumerate(riga, start=1) if j in (1, 2, 3, 4, 5, 6, 7, 13)}
            valori.update({
                8: f'=IF(OR(C{i}="",D{i}="",E{i}=""),"",ROUND(D{i}/100*C{i},0))',
                12: f'=IF(H{i}="","",H{i}*(E{i}+N(F{i})+N(G{i})))',
                9: f'=IF(OR(L{i}="",L{i}=0),"",H{i}*N(F{i})/L{i}*100)',
                10: f'=IF(OR(L{i}="",C{i}=0),"",H{i}*E{i}/C{i})',
                11: f'=IF(OR(L{i}="",C{i}=0),"",L{i}/C{i})',
            })
        for j, tipo in enumerate(_FMT_COL_BUDGET, start=1):
            cell = ws.cell(row=i, column=j, value=valori.get(j))
            if tipo in fmt_excel:
                cell.number_format = fmt_excel[tipo]
            if riga[0] == "TOTALE":
                cell.font = Font(bold=True)

    # Larghezze fisse: _auto_width misurerebbe il testo delle formule
    for col, w in zip("ABCDEFGHIJKLM", (12, 10, 16, 12, 11, 11, 11, 14, 11, 11, 11, 14, 30)):
        ws.column_dimensions[col].width = w
    return _to_buf(wb)


def _csv_budget(righe: list) -> io.BytesIO:
    out = io.StringIO()
    w = csv.writer(out, delimiter=';')
    w.writerow(_INT_EXPORT_BUDGET)
    for riga in righe:
        w.writerow([
            v.strftime('%d/%m/%Y') if isinstance(v, date)
            else ('' if v is None else (f"{v:.2f}".replace('.', ',') if isinstance(v, float) else v))
            for v in riga
        ])
    return io.BytesIO(out.getvalue().encode('utf-8-sig'))


def _pdf_budget(righe: list, titolo: str) -> io.BytesIO:
    def cella(v, tipo):
        if v is None:
            return "—" if tipo else ""
        if tipo == 'data':
            return v.strftime('%d/%m/%Y') if isinstance(v, date) else v
        if tipo == 'int':
            return f"{v:,}".replace(',', '.')
        if tipo == 'perc':
            return _pv(v, 1, "%")
        if tipo == 'euro':
            return _pv(v, 2, "€")
        return str(v)[:40]
    dati = [[cella(v, t) for v, t in zip(r, _FMT_COL_BUDGET)] for r in righe]
    stili = [("FONTNAME", (0, len(dati)), (-1, len(dati)), "Helvetica-Bold")]
    return _costruisci_pdf(titolo, _INT_EXPORT_BUDGET, dati, extra_stili=stili)


@router.get("/{hotel_code}/{season_year}/export")
def export_budget(
    hotel_code: str,
    season_year: int,
    version: str = Query('v1'),
    formato: str = Query('xlsx', pattern='^(xlsx|csv|pdf)$'),
    db: Session = Depends(get_db),
):
    """Export della tab Inserimento. L'xlsx si può reimportare con import-excel
    (stesse intestazioni; la riga TOTALE e le settimane vuote vengono ignorate)."""
    hotel = _hotel_o_404(hotel_code, db)
    righe = _righe_export_budget(hotel, season_year, version, db)
    titolo = f"Budget {hotel.name} {season_year} — versione {version}"
    return _risposta(
        formato, f"Budget_{hotel.code}_{season_year}_{version}",
        _xlsx_budget, _csv_budget, lambda r: _pdf_budget(r, titolo), righe,
    )


# ---------------------------------------------------------------------------
# Endpoint legacy (compatibilità con vecchio frontend)
# ---------------------------------------------------------------------------

@router.post("/{hotel_code}/{season_year}")
def salva_budget_legacy(hotel_code: str, season_year: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.get("/{hotel_code}/{season_year}", response_model=List[BudgetSettimanaOutput])
def lista_budget(
    hotel_code: str,
    season_year: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """Restituisce tutti i budget settimanali di un hotel per anno e versione."""
    hotel = _hotel_o_404(hotel_code, db)
    rows = (
        db.query(BudgetEntry)
        .filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.version == version,
        )
        .order_by(BudgetEntry.week_start)
        .all()
    )
    return [_row_to_output(r) for r in rows]


@router.get("/{hotel_code}/{season_year}/{week_start}", response_model=BudgetSettimanaOutput)
def budget_settimana(
    hotel_code: str,
    season_year: int,
    week_start: date,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
):
    """Restituisce il budget di una singola settimana."""
    hotel = _hotel_o_404(hotel_code, db)
    row = (
        db.query(BudgetEntry)
        .filter(
            BudgetEntry.hotel_id == hotel.id,
            BudgetEntry.season_year == season_year,
            BudgetEntry.week_start == week_start,
            BudgetEntry.version == version,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=404,
            detail=f"Nessun budget per {hotel_code} settimana {week_start} versione {version}",
        )
    return _row_to_output(row)
