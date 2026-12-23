"""
Test per il modulo Budget: calculator, router, versioning, confronto, proiezione.

Usa lo stesso DB di test (TEST_DATABASE_URL in .env) degli altri test suite.
"""

import os
import sys
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.testclient import TestClient

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import Base, get_db
from app.main import app
from app.models.revenue import BudgetConfig, BudgetEntry, BudgetPrevisioneCorrettivo, DailyRevenue, Hotel  # noqa: F401
from app.routers.budget import _calcola_e_salva
from app.services.budget_calculator import calcola_kpi_budget, calcola_mese_contabile

from tests._db import TEST_DB_URL  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def test_engine():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="module")
def TestSession(test_engine):
    return sessionmaker(bind=test_engine)


@pytest.fixture(scope="module")
def client(test_engine, TestSession):
    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    # id=None: nullable in DB, evita violazioni FK verso users (nessun utente reale nel DB di test)
    utente_finto = SimpleNamespace(id=None)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: utente_finto
    app.dependency_overrides[richiedi_admin] = lambda: utente_finto
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def pulisci_tabelle(test_engine):
    """Svuota le tabelle rilevanti e reinserisce hotel + stagioni base prima di ogni test."""
    with test_engine.connect() as conn:
        conn.execute(text(
            "TRUNCATE budget_entries, daily_revenue, hotel_seasons, hotels, imports, "
            "budget_previsione_correttivi RESTART IDENTITY CASCADE"
        ))
        conn.execute(text("DELETE FROM app_config WHERE key = 'budget_previsione_parametri'"))
        conn.execute(text("""
            INSERT INTO hotels (code, name, default_rooms) VALUES
            ('CLB', 'Club Hotel', 45),
            ('DPH', 'Hotel Du Parc', 43),
            ('INT', 'Hotel International', 45)
        """))
        # Stagione 2026 per DPH (usata nei test di proiezione e settimane mancanti)
        conn.execute(text("""
            INSERT INTO hotel_seasons (hotel_id, season_year, open_date, close_date, total_rooms)
            SELECT id, 2026, '2026-05-01', '2026-09-19', 43
            FROM hotels WHERE code = 'DPH'
        """))
        conn.commit()


# ---------------------------------------------------------------------------
# Dati di prova: le scritture del Budget via API sono passate a HotelOS v5 (qui rispondono 410),
# i test caricano i dati con le stesse funzioni della classica.
# ---------------------------------------------------------------------------

@contextmanager
def _db():
    gen = app.dependency_overrides[get_db]()
    try:
        yield next(gen)
    finally:
        gen.close()   # chiude la sessione anche se il caricamento fallisce (altrimenti il TRUNCATE si blocca)


def _metti(client, url, body):
    """Come il vecchio PUT /budget/{hotel}/{anno}/{settimana}: salva con KPI ricalcolati e rilegge la settimana."""
    _, hotel_code, anno, ws = url.strip('/').split('/')
    versione = body.get('version', 'v1')
    with _db() as db:
        hotel = db.query(Hotel).filter(Hotel.code == hotel_code).one()
        _calcola_e_salva(hotel=hotel, season_year=int(anno), week_start=date.fromisoformat(ws),
                         occupancy=body.get('occupancy'), adr=body.get('adr'), adr_fnb=body.get('adr_fnb'),
                         adr_extra=body.get('adr_extra'), version=versione, notes=body.get('notes'),
                         updated_by_id=None, db=db)
    return client.get(f"{url}?version={versione}")


def _correttivo(hotel_code, season_year, mese, correttivo_pct):
    """Come il vecchio PUT /budget-previsione/correttivi (correttivo_pct None = cancella)."""
    with _db() as db:
        db.query(BudgetPrevisioneCorrettivo).filter_by(hotel_code=hotel_code, season_year=season_year,
                                                       mese=mese).delete()
        if correttivo_pct is not None:
            db.add(BudgetPrevisioneCorrettivo(hotel_code=hotel_code, season_year=season_year, mese=mese,
                                              correttivo_pct=correttivo_pct))
        db.commit()


# ===========================================================================
# TEST 1-6 — budget_calculator.py
# ===========================================================================

class TestBudgetCalculator:
    def test_valori_corretti(self):
        """50% occ, ADR 100€, ADR F&B 40€, ADR Extra 10€, 100 camere disp."""
        kpi = calcola_kpi_budget(
            occupancy_pct=50.0, adr=100.0,
            adr_fnb=40.0, adr_extra=10.0,
            rooms_available=100,
        )
        # rs = round(50/100 * 100) = 50
        assert kpi.rooms_sold    == 50
        assert kpi.occupancy     == pytest.approx(50.0)
        assert kpi.revenue_rooms == pytest.approx(5000.0)
        assert kpi.revenue_fnb   == pytest.approx(50 * 40.0)
        assert kpi.revenue_extra == pytest.approx(50 * 10.0)
        assert kpi.revenue_total == pytest.approx(5000 + 2000 + 500)
        assert kpi.revpar        == pytest.approx(5000.0 / 100, rel=1e-4)

    def test_adr_fnb_zero_revenue_total_uguale_rooms(self):
        """adr_fnb = adr_extra = 0 → revenue_total = revenue_rooms."""
        kpi = calcola_kpi_budget(50.0, 100.0, 0, 0, 100)
        assert kpi.rooms_sold    == 50
        assert kpi.revenue_rooms == pytest.approx(5000.0)
        assert kpi.revenue_total == pytest.approx(5000.0)
        assert kpi.revenue_fnb   == pytest.approx(0.0)

    def test_divisioni_per_zero(self):
        """rooms_available=0 → rs=0 → revpar, trevpar, rmc = None."""
        kpi = calcola_kpi_budget(50.0, 80.0, 40.0, 10.0, 0)
        assert kpi.rooms_sold == 0
        assert kpi.revpar    is None
        assert kpi.trevpar   is None
        assert kpi.rmc       is None

    def test_occupancy_none(self):
        """occupancy_pct=None → rooms_sold=None → revenue_rooms=None."""
        kpi = calcola_kpi_budget(None, 80.0, 40.0, 10.0, 301)
        assert kpi.rooms_sold    is None
        assert kpi.revenue_rooms is None

    def test_rooms_sold_mezzo_per_eccesso(self):
        """50% di 301 = 150,5 → 151, come Math.round() del frontend (non 150 di round())."""
        assert calcola_kpi_budget(50.0, 100.0, 0.0, 0.0, 301).rooms_sold == 151

    def test_inc_somma_a_100(self):
        """Le tre incidenze sommano a 100%."""
        kpi = calcola_kpi_budget(60.0, 100.0, 40.0, 10.0, 100)
        somma = (kpi.inc_rooms or 0) + (kpi.inc_fnb or 0) + (kpi.inc_extra or 0)
        assert somma == pytest.approx(100.0, abs=0.01)

    def test_rmc_corretto(self):
        """RMC = revenue_total / rooms_sold: 10 cam, ADR 100, F&B 0, Extra 0."""
        kpi = calcola_kpi_budget(10.0, 100.0, 0.0, 0.0, 100)
        assert kpi.rooms_sold == 10
        assert kpi.rmc == pytest.approx(1000.0 / 10)


# ===========================================================================
# TEST 7-10 — calcola_mese_contabile
# ===========================================================================

class TestMeseContabile:
    def test_aprile_maggioranza(self):
        """26/04–02/05: aprile=5 giorni → aprile."""
        mese, anno = calcola_mese_contabile(date(2026, 4, 26), date(2026, 5, 2))
        assert mese == 4

    def test_luglio_maggioranza(self):
        """28/06–04/07: luglio=4 giorni → luglio."""
        mese, anno = calcola_mese_contabile(date(2026, 6, 28), date(2026, 7, 4))
        assert mese == 7

    def test_mese_unico(self):
        """Settimana tutta in agosto → agosto."""
        mese, anno = calcola_mese_contabile(date(2026, 8, 1), date(2026, 8, 7))
        assert mese == 8

    def test_marzo_aprile(self):
        """29/03–04/04: aprile=4 → aprile."""
        mese, anno = calcola_mese_contabile(date(2026, 3, 29), date(2026, 4, 4))
        assert mese == 4


# ===========================================================================
# TEST ENDPOINT — GET lista vuota
# ===========================================================================

def test_get_budget_lista_vuota(client):
    resp = client.get("/budget/CLB/2026")
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_budget_hotel_inesistente_404(client):
    resp = client.get("/budget/XXX/2026")
    assert resp.status_code == 404


# ===========================================================================
# TEST PUT — inserimento singola settimana con KPI calcolati
# ===========================================================================

def test_put_budget_calcola_kpi(client):
    """PUT con occupancy=70% → camere_vendute derivato, KPI calcolati."""
    resp = _metti(client, "/budget/DPH/2026/2026-06-06", {
        'version': 'v1',
        'occupancy': 70.0,
        'adr': 100.0,
        'adr_fnb': 40.0,
        'adr_extra': 10.0,
    })
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d['occupancy']      == pytest.approx(70.0)
    assert d['camere_vendute'] is not None        # derivato da occupancy
    assert d['revenue_rooms']  is not None
    assert d['revenue_total']  > d['revenue_rooms']
    assert d['mese_contabile'] is not None


def test_put_budget_mese_contabile_luglio(client):
    """week 28/06–04/07: luglio=4 giorni → mese contabile luglio."""
    resp = _metti(client, "/budget/DPH/2026/2026-06-28", {
        'occupancy': 50.0, 'adr': 70.0,
    })
    d = resp.json()
    assert d['mese_contabile'] == 7
    assert d['anno_contabile'] == 2026


def test_put_budget_upsert_non_duplica(client):
    """PUT ripetuto → aggiorna il valore, non crea duplicato."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 50.0, 'adr': 60.0})
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 80.0, 'adr': 85.0})
    resp = client.get("/budget/DPH/2026?version=v1")
    data = resp.json()
    assert len(data) == 1
    assert data[0]['occupancy'] == pytest.approx(80.0)


# ===========================================================================
# TEST VERSIONING
# ===========================================================================

def test_versioni_indipendenti(client):
    """v2 non sovrascrive v1."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'version': 'v1', 'occupancy': 70.0, 'adr': 80.0})
    _metti(client, "/budget/DPH/2026/2026-06-06", {'version': 'v2', 'occupancy': 90.0, 'adr': 200.0})
    v1 = client.get("/budget/DPH/2026/2026-06-06?version=v1").json()
    v2 = client.get("/budget/DPH/2026/2026-06-06?version=v2").json()
    assert v1['occupancy'] == pytest.approx(70.0)
    assert v2['occupancy'] == pytest.approx(90.0)


def test_lista_versioni(client):
    _metti(client, "/budget/DPH/2026/2026-06-06", {'version': 'v1', 'occupancy': 70.0, 'adr': 80.0})
    _metti(client, "/budget/DPH/2026/2026-06-06", {'version': 'v2', 'occupancy': 70.0, 'adr': 80.0})
    resp = client.get("/budget/DPH/2026/versions")
    assert set(resp.json()['versions']) == {'v1', 'v2'}


# ===========================================================================
# TEST CONFRONTO actual vs budget
# ===========================================================================

def test_confronto_senza_actual(client):
    """Senza daily_revenue → dati_disponibili=False."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 70.0, 'adr': 80.0, 'adr_fnb': 40.0})
    resp = client.get("/budget/DPH/2026/confronto?version=v1")
    sett = resp.json()['settimane']
    assert sett[0]['dati_disponibili'] is False
    assert sett[0]['budget']['revenue_rooms'] is not None


def test_confronto_con_actual(client, test_engine):
    """Con daily_revenue → scostamento calcolato."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 70.0, 'adr': 80.0, 'adr_fnb': 40.0})
    with test_engine.connect() as conn:
        dph_id = conn.execute(text("SELECT id FROM hotels WHERE code='DPH'")).scalar()
        for i in range(7):
            giorno = date(2026, 6, 6) + timedelta(days=i)
            conn.execute(text("""
                INSERT INTO daily_revenue
                  (hotel_code, hotel_id, data, rooms_sold, rooms_available, pax,
                   revenue_rooms, revenue_fnb, revenue_extra, revenue_total, snapshot_date)
                VALUES ('DPH', :hid, :data, 5, 43, 10, 400, 200, 50, 650, '2026-06-01')
            """), {'hid': dph_id, 'data': giorno})
        conn.commit()
    resp = client.get("/budget/DPH/2026/confronto?version=v1")
    sett = resp.json()['settimane']
    assert sett[0]['dati_disponibili'] is True
    assert sett[0]['actual']['revenue_total'] == pytest.approx(650 * 7, rel=1e-3)


# ===========================================================================
# TEST PROIEZIONE
# ===========================================================================

def _riga_revenue(conn, data, snapshot, rooms_sold, revenue_rooms, hotel='DPH'):
    hid = conn.execute(text("SELECT id FROM hotels WHERE code=:c"), {'c': hotel}).scalar()
    conn.execute(text("""
        INSERT INTO daily_revenue
          (hotel_code, hotel_id, data, rooms_sold, rooms_available, pax,
           revenue_rooms, revenue_fnb, revenue_extra, revenue_total, snapshot_date)
        VALUES (:h, :hid, :data, :rs, 43, 10, :rr, 0, 0, :rr, :snap)
    """), {'h': hotel, 'hid': hid, 'data': data, 'rs': rooms_sold, 'rr': revenue_rooms, 'snap': snapshot})


def test_proiezione_mix_consuntivo_budget(client, test_engine):
    """Sett. 1 chiusa prima della snapshot → consuntivo; sett. 2 senza OTB né storico → budget."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 70.0, 'adr': 80.0})
    _metti(client, "/budget/DPH/2026/2026-06-13", {'occupancy': 60.0, 'adr': 70.0})
    sett2_rev_rooms = client.get("/budget/DPH/2026/2026-06-13?version=v1").json()['revenue_rooms']

    with test_engine.connect() as conn:
        for i in range(7):
            _riga_revenue(conn, date(2026, 6, 6) + timedelta(days=i), '2026-06-13', 5, 400)
        conn.commit()
    d = client.get("/budget/DPH/2026/proiezione?version=v1").json()
    assert d['settimane_completate'] == 1
    assert d['settimane_totali']     == 2
    assert d['pct_stagione_completata'] == pytest.approx(50.0)
    assert [r['tipo'] for r in d['dettaglio']] == ['consuntivo', 'budget']
    assert d['stagione_proiezione']['revenue_rooms'] == pytest.approx(400 * 7 + sett2_rev_rooms, rel=1e-3)


def test_proiezione_trend_soglia_5_per_cento(client, test_engine):
    """Trend: scostamento oltre ±5% → sopra/sotto budget, non 'in_linea' (soglia 0.05, non 5)."""
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 70.0, 'adr': 80.0})
    with test_engine.connect() as conn:
        for i in range(7):
            _riga_revenue(conn, date(2026, 6, 6) + timedelta(days=i), '2026-06-13', 5, 400)
        conn.commit()
    d = client.get("/budget/DPH/2026/proiezione?version=v1").json()
    assert d['trend'] == 'sotto_budget'


def _storico_pickup(conn):
    """2025: sett. 05/07 con OTB 1000 € a 28 giorni e finale 2000 €. 2026: sett. 04/07 con OTB 1500 €
    a 28 giorni (snapshot 06/06), sett. 30/05 già chiusa, sett. 01/08 senza storico."""
    _riga_revenue(conn, date(2025, 7, 5), '2025-06-07', 10, 1000)
    _riga_revenue(conn, date(2025, 7, 5), '2025-07-14', 20, 2000)
    _riga_revenue(conn, date(2026, 5, 30), '2026-06-06', 30, 3000)
    _riga_revenue(conn, date(2026, 7, 4), '2026-06-06', 15, 1500)
    _riga_revenue(conn, date(2026, 8, 1), '2026-06-06', 5, 500)
    conn.commit()


def test_previsione_pickup_media_moltiplicativo_additivo(test_engine, TestSession):
    from app.services.pickup_forecast import previsione_stagione
    with test_engine.connect() as conn:
        _storico_pickup(conn)
    db = TestSession()
    try:
        sett = [date(2026, 5, 30), date(2026, 7, 4), date(2026, 8, 1)]
        r = previsione_stagione(db, 'DPH', 2026, sett, oggi=date(2026, 6, 10))
        assert r['snapshot'] == date(2026, 6, 6)
        assert r['anni_storico'] == [2025]
        s = r['settimane']
        assert s[date(2026, 5, 30)]['tipo'] == 'consuntivo'
        assert s[date(2026, 5, 30)]['valori']['revenue_rooms'] == pytest.approx(3000)
        prev = s[date(2026, 7, 4)]
        assert prev['tipo'] == 'previsione'
        assert prev['anticipo_giorni'] == 28
        # moltiplicativo 1500×2 = 3000, additivo 1500+1000 = 2500 → media 2750
        assert prev['valori']['revenue_rooms'] == pytest.approx(2750)
        assert prev['valori']['revenue_total'] == pytest.approx(2750)
        # camere: 15×2 = 30, 15+10 = 25 → 27,5
        assert prev['valori']['rooms_sold'] == pytest.approx(27.5)
        assert s[date(2026, 8, 1)]['tipo'] == 'senza_dati'

        # correttivo −20% solo sul pickup (1250 € → 1000 €), l'OTB resta intero
        r = previsione_stagione(db, 'DPH', 2026, sett, oggi=date(2026, 6, 10),
                                parametri={'correttivi': {7: -20}})
        assert r['settimane'][date(2026, 7, 4)]['valori']['revenue_rooms'] == pytest.approx(2500)
        assert r['settimane'][date(2026, 7, 4)]['correttivo_pct'] == -20
    finally:
        db.close()


def test_previsione_camere_non_superano_disponibili(test_engine, TestSession):
    from app.services.pickup_forecast import previsione_stagione
    with test_engine.connect() as conn:
        _riga_revenue(conn, date(2025, 7, 5), '2025-06-07', 10, 1000)
        _riga_revenue(conn, date(2025, 7, 5), '2025-07-14', 40, 4000)
        _riga_revenue(conn, date(2026, 7, 4), '2026-06-06', 30, 3000)
        conn.commit()
    db = TestSession()
    try:
        r = previsione_stagione(db, 'DPH', 2026, [date(2026, 7, 4)], oggi=date(2026, 6, 10))
        assert r['settimane'][date(2026, 7, 4)]['valori']['rooms_sold'] == 43
    finally:
        db.close()


def test_proiezione_endpoint_usa_previsione(client, test_engine):
    """Settimana futura con storico → tipo 'previsione', proiezione = previsione pickup."""
    _metti(client, "/budget/DPH/2026/2026-07-04", {'occupancy': 70.0, 'adr': 80.0})
    with test_engine.connect() as conn:
        _storico_pickup(conn)
    d = client.get("/budget/DPH/2026/proiezione?version=v1").json()
    r = d['dettaglio'][0]
    assert r['tipo'] == 'previsione'
    assert r['otb']['revenue_rooms'] == pytest.approx(1500)
    assert d['stagione_proiezione']['revenue_rooms'] == pytest.approx(2750)
    assert d['stagione_otb']['revenue_rooms'] == pytest.approx(1500)
    assert d['snapshot_otb'] == '2026-06-06'


def test_correttivi_mese_prevale_su_stagione(client, test_engine):
    """Correttivo di luglio −20% prevale su quello di stagione +10%; null lo cancella."""
    _metti(client, "/budget/DPH/2026/2026-07-04", {'occupancy': 70.0, 'adr': 80.0})
    with test_engine.connect() as conn:
        _storico_pickup(conn)
    def proiezione():
        return client.get("/budget/DPH/2026/proiezione?version=v1").json()

    _correttivo('DPH', 2026, 0, 10)
    # pickup previsto 1250 € → +10% = 1375
    assert proiezione()['stagione_proiezione']['revenue_rooms'] == pytest.approx(1500 + 1375)

    _correttivo('DPH', 2026, 7, -20)
    d = proiezione()
    assert d['stagione_proiezione']['revenue_rooms'] == pytest.approx(2500)
    assert d['dettaglio'][0]['correttivo_pct'] == -20
    assert d['correttivi'] == [{'mese': None, 'correttivo_pct': 10}, {'mese': 7, 'correttivo_pct': -20}]

    _correttivo('DPH', 2026, 7, None)
    assert proiezione()['stagione_proiezione']['revenue_rooms'] == pytest.approx(1500 + 1375)

    # altra stagione: nessun effetto
    _correttivo('DPH', 2027, 0, -50)
    assert proiezione()['stagione_proiezione']['revenue_rooms'] == pytest.approx(1500 + 1375)

    g = client.get("/budget-previsione/correttivi?anno=2026").json()
    assert g['mesi'] == [5, 6, 7, 8, 9]
    assert [h['code'] for h in g['hotel']] == ['DPH']
    assert g['righe'][0]['correttivo_pct'] == 10


def _storico_controllo(conn):
    """3 settimane di giugno: 2025 OTB 1000 € a 28gg → finale 2000 €; 2026 OTB 1000 € a 28gg →
    finale 1800 €. L'algoritmo prevede 2000 € (vendite attese 1000) contro 1800 reali (800)."""
    for k in range(3):
        g25 = date(2025, 6, 7) + timedelta(days=7 * k)
        g26 = date(2026, 6, 6) + timedelta(days=7 * k)
        _riga_revenue(conn, g25, g25 - timedelta(days=28), 10, 1000)
        _riga_revenue(conn, g25, '2025-07-07', 20, 2000)
        _riga_revenue(conn, g26, g26 - timedelta(days=28), 10, 1000)
        _riga_revenue(conn, g26, '2026-07-06', 18, 1800)
    conn.commit()


def test_controllo_previsione_suggerisce_correttivo(test_engine, TestSession):
    from app.services.pickup_forecast import controllo_previsione
    with test_engine.connect() as conn:
        _storico_controllo(conn)
    db = TestSession()
    try:
        c = controllo_previsione(db, 'DPH', 2026, oggi=date(2026, 7, 10))
        assert c['snapshot'] == date(2026, 7, 6)
        assert len(c['settimane']) == 3
        a28 = next(a for a in c['per_anticipo'] if a['anticipo_giorni'] == 28)
        assert a28['n_settimane'] == 3
        assert a28['pickup_previsto'] == pytest.approx(3000)
        assert a28['pickup_reale'] == pytest.approx(2400)
        assert a28['suggerito_pct'] == -20
        assert a28['scostamento_pct'] == pytest.approx(11.1)     # sovrastima
        assert a28['errore_medio_pct'] == pytest.approx(11.1)
        assert next(a for a in c['per_anticipo'] if a['anticipo_giorni'] == 14)['n_settimane'] == 0
        assert c['complessivo']['suggerito_pct'] == -20

        # ritmo: giugno 2026 alla snapshot 06/07 (5400 €) vs 2025 al 07/07 (6000 €)
        giugno = next(r for r in c['ritmo'] if r['mese'] == 6)
        assert giugno['otb'] == pytest.approx(5400)
        assert giugno['otb_anno_prec'] == pytest.approx(6000)
        assert giugno['delta_pct'] == pytest.approx(-10.0)

        # peso zero su un anno senza dati: nessuna divisione per zero, stesso risultato
        c = controllo_previsione(db, 'DPH', 2026, oggi=date(2026, 7, 10),
                                 parametri={'peso_anni': [1, 0]})
        assert c['complessivo']['suggerito_pct'] == -20
    finally:
        db.close()


def test_controllo_pochi_dati_niente_suggerimento(test_engine, TestSession):
    from app.services.pickup_forecast import controllo_previsione
    with test_engine.connect() as conn:
        _storico_pickup(conn)     # una sola settimana con storico, non ancora chiusa
        _riga_revenue(conn, date(2026, 7, 4), '2026-07-13', 20, 2000)
        conn.commit()
    db = TestSession()
    try:
        c = controllo_previsione(db, 'DPH', 2026, oggi=date(2026, 7, 20))
        assert c['complessivo']['n_settimane'] == 1
        assert c['complessivo']['suggerito_pct'] is None
    finally:
        db.close()


def test_controllo_endpoint(client, test_engine):
    with test_engine.connect() as conn:
        _storico_controllo(conn)
    d = client.get("/budget-previsione/controllo?anno=2026").json()
    assert d['anticipi_giorni'] == [14, 28, 56]
    dph = d['hotel'][0]
    assert dph['hotel_code'] == 'DPH'
    assert dph['snapshot'] == '2026-07-06'
    assert dph['complessivo']['suggerito_pct'] == -20
    assert dph['correttivo_stagione'] is None


def test_parametri_algoritmo(client, test_engine):
    """Default e parametri salvati (solo moltiplicativo → 3000 €)."""
    g = client.get("/budget-previsione/parametri").json()
    assert g['valori']['peso_moltiplicativo'] == 0.5
    assert g['default']['finestra_settimane'] == 2

    _metti(client, "/budget/DPH/2026/2026-07-04", {'occupancy': 70.0, 'adr': 80.0})
    with test_engine.connect() as conn:
        _storico_pickup(conn)
    with test_engine.connect() as conn:
        conn.execute(text("INSERT INTO app_config (key, value) VALUES ('budget_previsione_parametri', :v)"),
                     {'v': '{"peso_moltiplicativo": 1}'})
        conn.commit()
    d = client.get("/budget/DPH/2026/proiezione?version=v1").json()
    assert d['stagione_proiezione']['revenue_rooms'] == pytest.approx(3000)
    # le chiavi non salvate restano ai predefiniti
    assert client.get("/budget-previsione/parametri").json()['valori']['finestra_settimane'] == 2


# ===========================================================================
# TEST AGGREGAZIONE MENSILE
# ===========================================================================

def test_confronto_mensile_raggruppa_per_mese(client):
    """Confronto mensile aggrega le settimane per mese_contabile."""
    # Apr: 1 sett, Mag: 2 sett
    _metti(client, "/budget/DPH/2026/2026-04-25", {'occupancy': 50.0, 'adr': 60.0})
    _metti(client, "/budget/DPH/2026/2026-05-02", {'occupancy': 55.0, 'adr': 70.0})
    _metti(client, "/budget/DPH/2026/2026-05-09", {'occupancy': 60.0, 'adr': 80.0})
    resp = client.get("/budget/DPH/2026/confronto/mensile?version=v1")
    assert resp.status_code == 200
    mesi = resp.json()['mesi']
    assert len({m['mese_contabile'] for m in mesi}) >= 2


# ===========================================================================
# TEST FK hotel_id in daily_revenue (mantenuti dalla versione precedente)
# ===========================================================================

def test_hotel_id_viene_popolato_su_insert(test_engine):
    with test_engine.connect() as conn:
        clb_id = conn.execute(text("SELECT id FROM hotels WHERE code = 'CLB'")).scalar()
        conn.execute(text("""
            INSERT INTO daily_revenue
              (hotel_code, data, rooms_sold, rooms_available, pax,
               revenue_rooms, revenue_fnb, revenue_extra, revenue_total,
               snapshot_date, hotel_id)
            VALUES
              ('CLB', '2026-06-01', 30, 45, 60, 2000, 500, 100, 2600,
               '2026-05-08', :hotel_id)
        """), {"hotel_id": clb_id})
        conn.commit()
        hotel_id_letto = conn.execute(
            text("SELECT hotel_id FROM daily_revenue WHERE data = '2026-06-01'")
        ).scalar()
    assert hotel_id_letto == clb_id


def test_hotel_id_fk_rifiuta_id_non_valido(test_engine):
    with pytest.raises(Exception) as exc_info:
        with test_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO daily_revenue
                  (hotel_code, data, rooms_sold, rooms_available, pax,
                   revenue_rooms, revenue_fnb, revenue_extra, revenue_total,
                   snapshot_date, hotel_id)
                VALUES
                  ('CLB', '2026-06-02', 10, 45, 20, 800, 200, 0, 1000,
                   '2026-05-08', 99999)
            """))
            conn.commit()
    assert ("foreign key" in str(exc_info.value).lower()
            or "violates" in str(exc_info.value).lower()
            or "IntegrityError" in type(exc_info.value).__name__)


# ===========================================================================
# TEST EXPORT TAB INSERIMENTO (reimportabile)
# ===========================================================================

def test_export_budget_formati_e_totale(client):
    _metti(client, "/budget/DPH/2026/2026-06-06", {'occupancy': 60.0, 'adr': 100.0, 'adr_fnb': 20.0})
    _metti(client, "/budget/DPH/2026/2026-06-13", {'occupancy': 100.0, 'adr': 200.0})
    for formato in ('xlsx', 'csv', 'pdf'):
        resp = client.get(f"/budget/DPH/2026/export?version=v1&formato={formato}")
        assert resp.status_code == 200, formato
        assert f'Budget_DPH_2026_v1.{formato}' in resp.headers['content-disposition']

    import io
    import openpyxl
    resp = client.get("/budget/DPH/2026/export?version=v1&formato=xlsx")
    righe = list(openpyxl.load_workbook(io.BytesIO(resp.content)).active.iter_rows(values_only=True))
    # Stagione 01/05–19/09: settimane dal 25/04 (sabato) al 19/09 → 22 + intestazione + TOTALE
    assert len(righe) == 1 + 22 + 1
    # Input come valori, campi calcolati come formule (si ricalcolano modificando gli input in Excel)
    sett = next(r for r in righe if r[0] is not None and str(r[0]).startswith('2026-06-06'))
    assert sett[3] == 60.0 and sett[4] == 100.0
    assert sett[7].startswith('=') and 'ROUND(' in sett[7]
    assert all(str(v).startswith('=') for v in sett[8:12])
    tot = righe[-1]
    assert tot[0] == 'TOTALE'
    n = len(righe) - 1  # ultima riga dati
    assert tot[7] == f'=SUM(H2:H{n})'
    assert tot[4] == f'=IF(H{n + 1}=0,"",SUMPRODUCT(H2:H{n},E2:E{n})/H{n + 1})'  # ADR sui totali


# ===========================================================================
# SCRITTURE PASSATE A HOTELOS V5 (23/12/2026): 410 con il rimando
# ===========================================================================

@pytest.mark.parametrize('metodo,url', [
    ('put', "/budget/DPH/2026/2026-06-06"),
    ('post', "/budget/DPH/2026"),
    ('post', "/budget/DPH/2026/bulk"),
    ('post', "/budget/DPH/2026/version"),
    ('post', "/budget/DPH/2026/import-excel"),
    ('post', "/budget/DPH/2026/precompila-anno-precedente"),
    ('put', "/budget-previsione/parametri"),
    ('put', "/budget-previsione/correttivi"),
])
def test_scritture_passate_a_v5(client, metodo, url):
    r = getattr(client, metodo)(url, json={})
    assert r.status_code == 410
    assert 'hotelos5.kmdimare-hub.com/m/budget' in r.json()['detail']
    assert client.get("/budget/DPH/2026").json() == []
