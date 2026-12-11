"""Test scheda ISA del Cash Flow: calcoli puri (giorni, percentuali a 100, canali, struttura dalla causale) e API
con dati sintetici (hotel, stagione, camere, Revenue, prenotazioni, versamenti della tassa inventati), PDF."""
import os
import sys
from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app.auth import richiedi_admin, richiedi_utente_attivo  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.prenotazioni import PrenotazioneCancellata, PrenotazioneCancellataImport  # noqa: E402
from app.models.revenue import DailyRevenue, Hotel, HotelSeason  # noqa: E402
from app.models.rooms import Room  # noqa: E402
from app.models.tesoreria import TesoreriaCategoria, TesoreriaConto, TesoreriaMovimento  # noqa: E402
from app.services.tesoreria_isa import (  # noqa: E402
    CANALI_DEFAULT, chiave_canale, conta_giorni, percentuali_a_100, scostamento_pct, struttura_da_causale,
    vendite_per_gruppo,
)

from tests._db import TEST_DB_URL  # noqa: E402

ADMIN = SimpleNamespace(id=None, ruolo="admin")
ANNO = 2031   # anno sintetico, lontano dai dati reali


# ── Calcoli puri ──────────────────────────────────────────────────────────────

def test_giorni_con_chiusura_compresa_e_giorni_vuoti():
    a, c = date(ANNO, 6, 1), date(ANNO, 6, 10)
    pax = {a + timedelta(days=i): 5 for i in range(8)} | {date(ANNO, 6, 9): 0}    # manca il 10/06
    g = conta_giorni(a, c, pax)
    assert g["apertura"] == 10
    assert g["senza_presenze"] == [date(ANNO, 6, 9)]
    assert g["senza_dati"] == [date(ANNO, 6, 10)]
    assert g["presenze"] == 40


def test_percentuali_sommano_sempre_cento():
    p = percentuali_a_100({"a": D(1), "b": D(1), "c": D(1)})
    assert sum(p.values()) == 100 and sorted(p.values()) == [D("33.33"), D("33.33"), D("33.34")]
    assert percentuali_a_100({"a": D(0), "b": D(0)}) == {"a": None, "b": None}


def test_canali_normalizzati_e_mr_preno_diretta():
    assert chiave_canale("Booking. com ") == "bookingcom" == chiave_canale("Booking.Com")
    v = vendite_per_gruppo([("Mr Preno", D(700)), ("Booking. com", D(300)), ("Nuovo canale", D(50))], CANALI_DEFAULT)
    assert v["gruppi"]["diretta"] == 700 and v["gruppi"]["intermediata"] == 300
    assert v["da_classificare"] == ["Nuovo canale"]


@pytest.mark.parametrize("testo, atteso", [
    ("imposta di soggiorno giugno hotel du parc", "DPH"),
    ("Imposta di soggiorno giugno hotel CLUB", "CLB"),
    ("imposta di soggiorno maggio hotel international", "INT"),
    ("IMPOSTA DI SOGGIORNO LUGL", None),
    ("imposta di soggiorno club e du parc", None),     # due strutture: da assegnare a mano
])
def test_struttura_dalla_causale(testo, atteso):
    assert struttura_da_causale(testo) == atteso


def test_scostamento_istat():
    assert scostamento_pct(D(1010), D(1000)) == D("1.0")
    assert scostamento_pct(D(1000), None) is None


# ── API ───────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def test_engine():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="module")
def Sessione(test_engine):
    return sessionmaker(bind=test_engine)


@pytest.fixture(scope="module")
def client(Sessione):
    def override_get_db():
        db = Sessione()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: ADMIN
    app.dependency_overrides[richiedi_admin] = lambda: ADMIN
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def dati(test_engine, Sessione):
    with test_engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE tesoreria_isa_valori, tesoreria_isa_versamenti, tesoreria_movimenti, tesoreria_categorie, "
            "tesoreria_conti, daily_revenue, prenotazioni_cancellate, prenotazioni_cancellate_imports, rooms, "
            "hotel_seasons, hotels, app_config, module_permissions, modules RESTART IDENTITY CASCADE"))
        conn.execute(text("INSERT INTO modules (code, name, ordine, attivo) VALUES ('tesoreria', 'TESORERIA', 30, true)"))
        conn.execute(text("INSERT INTO module_permissions (module_code, ruolo, puo_vedere, puo_modificare, puo_importare) "
                          "VALUES ('tesoreria', 'admin', true, true, true)"))
    db = Sessione()
    h = Hotel(code="DPH", name="Hotel Prova", default_rooms=3)
    db.add(h)
    db.flush()
    db.add(HotelSeason(hotel_id=h.id, season_year=ANNO, open_date=date(ANNO, 6, 1), close_date=date(ANNO, 6, 5),
                       total_rooms=3))
    db.add_all([Room(code=f"T{i}", hotel_id=h.id, struttura_code="DPH", posti_letto=2, attiva=True) for i in range(3)])
    db.add(Room(code="T9", hotel_id=h.id, struttura_code="DPH", posti_letto=4, attiva=False))
    for i, pax in enumerate([4, 6, 0, 2, 3]):
        db.add(DailyRevenue(hotel_code="DPH", data=date(ANNO, 6, 1) + timedelta(days=i), pax=pax, rooms_sold=1,
                            rooms_available=3, snapshot_date=date(ANNO, 6, 1)))
    # snapshot più vecchia con numeri diversi: non va sommata
    db.add(DailyRevenue(hotel_code="DPH", data=date(ANNO, 6, 1), pax=99, snapshot_date=date(ANNO, 5, 1)))
    imp = PrenotazioneCancellataImport(nome_file="prova.csv", anno=ANNO, tipo="non_disdetta")
    db.add(imp)
    db.flush()
    for canale, importo, tassa, cancellata in [("Mr Preno", 600, "20", False), ("Booking. com", 210, "10", False),
                                               ("Booking. com", 5000, "0", True)]:
        db.add(PrenotazioneCancellata(
            import_id=imp.id, hotel_code="DPH", data_rilevata=date(ANNO, 1, 1), canale=canale, canale_vendita=canale,
            data_prenotazione=date(ANNO, 1, 1), arrivo=date(ANNO, 6, 2), partenza=date(ANNO, 6, 4), importo=importo,
            cancellata=cancellata, dati_grezzi={"Totale tassa soggiorno": tassa}, cliente=f"Cliente {importo}"))
    conto = TesoreriaConto(codice="CC", nome="Conto", tipo="conto", iban="IT00X0000000000000000000001")
    cat = TesoreriaCategoria(codice="tassa_soggiorno", nome="Tassa di soggiorno", tipo="uscita")
    db.add_all([conto, cat])
    db.flush()
    for i, (giorno, importo, testo) in enumerate([
        (date(ANNO, 7, 8), "-30", "imposta di soggiorno giugno hotel du parc"),
        (date(ANNO, 7, 8), "-40", "imposta di soggiorno giugno hotel club"),
        (date(ANNO, 10, 15), "-12.50", "IMPOSTA DI SOGGIORNO LUGL"),
        (date(ANNO, 3, 1), "-500", "imposta di soggiorno hotel du parc anno prima"),    # fuori finestra
    ]):
        db.add(TesoreriaMovimento(conto_id=conto.id, data_contabile=giorno, importo=D(importo), descrizione=testo,
                                  impronta=f"H:{i}", categoria_id=cat.id))
    db.commit()
    db.close()


def _voci(r):
    return {v["codice"]: v for v in r["voci"]}


def test_valori_calcolati(client):
    r = client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"})
    assert r.status_code == 200, r.text
    d = r.json()
    v = _voci(d)
    assert v["camere"]["valore"] == 3 and v["posti_letto"]["valore"] == 6
    assert v["presenze"]["valore"] == 15                           # ultima snapshot, mai la somma
    assert v["giorni_apertura"]["valore"] == 5 and v["giorni_senza_presenze"]["valore"] == 1
    assert v["tassa_soggiorno"]["valore"] == 30                    # solo quello con du parc nella causale
    assert v["vendita_diretta"]["valore"] == 74.36 and v["vendita_intermediata"]["valore"] == 25.64   # 580 e 200, senza tassa
    assert v["presenze_gratuite"]["valore"] is None
    assert [x["origine"] for x in d["versamenti"]] == ["causale", "causale", "da_assegnare"]


def test_correzione_a_mano_e_ripristino(client):
    corpo = {"anno": ANNO, "struttura": "DPH", "voce": "presenze", "valore": 14}
    v = _voci(client.put("/tesoreria/isa/valore", json=corpo).json())["presenze"]
    assert (v["valore"], v["automatico"], v["manuale"]) == (14, 15, 14)
    v = _voci(client.put("/tesoreria/isa/valore", json={**corpo, "valore": None}).json())["presenze"]
    assert v["valore"] == 15 and v["manuale"] is None
    assert client.put("/tesoreria/isa/valore", json={**corpo, "voce": "inventata"}).status_code == 422


def test_avviso_istat(client):
    r = client.put("/tesoreria/isa/valore", json={"anno": ANNO, "struttura": "DPH", "voce": "presenze_istat", "valore": 12})
    d = r.json()
    assert d["istat"]["scostamento_pct"] == 25.0
    assert any("ISTAT" in a for a in d["avvisi"])


def test_versamento_assegnato_a_mano_ed_escluso(client):
    da_assegnare = client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json()["versamenti"][2]
    client.put(f"/tesoreria/isa/versamenti/{da_assegnare['id']}", json={"struttura": "DPH"})
    assert _voci(client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json())[
        "tassa_soggiorno"]["valore"] == 42.5
    du_parc = client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json()["versamenti"][0]
    client.put(f"/tesoreria/isa/versamenti/{du_parc['id']}", json={"struttura": None})        # altra stagione
    d = client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json()
    assert _voci(d)["tassa_soggiorno"]["valore"] == 12.5 and d["versamenti"][0]["origine"] == "esclusa"
    client.put(f"/tesoreria/isa/versamenti/{du_parc['id']}", json={"automatico": True})
    assert _voci(client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json())[
        "tassa_soggiorno"]["valore"] == 42.5


def test_canale_riclassificato(client):
    client.put("/tesoreria/isa/canali", json={"chiave": "Booking. com", "gruppo": "diretta"})
    v = _voci(client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json())
    assert v["vendita_diretta"]["valore"] == 100.0 and v["vendita_intermediata"]["valore"] == 0.0
    assert client.put("/tesoreria/isa/canali", json={"chiave": "x", "gruppo": "boh"}).status_code == 422


def test_anagrafica_e_pdf(client):
    an = {"dichiarante": "Mario Prova", "cf_dichiarante": "PRVMRA00A01H501X", "societa": "Prova S.r.l.",
          "cf_societa": "00000000000", "comune": "Paese", "provincia": "XX", "via": "Via Finta", "civico": "1"}
    assert client.put("/tesoreria/isa/anagrafica", json=an).json() == an
    assert client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "DPH"}).json()["anagrafica_completa"]
    r = client.get("/tesoreria/isa/pdf", params={"anno": ANNO, "struttura": "DPH"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert client.get("/tesoreria/isa", params={"anno": ANNO, "struttura": "BON"}).status_code == 422
