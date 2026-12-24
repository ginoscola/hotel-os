"""Prenotazioni Welcome e Maturato passati a HotelOS v5 (24/12/2026): le scritture rispondono 410 con il rimando,
le letture restano. I test dell'import (BeSafe, escluse) sono in v5 (`tests/test_forecast.py`)."""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app.auth import richiedi_admin, richiedi_utente_attivo  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

from tests._db import TEST_DB_URL  # noqa: E402

@pytest.fixture(scope="module")
def sessione():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    yield Session
    engine.dispose()


@pytest.fixture(scope="module")
def client(sessione):
    def override_get_db():
        db = sessione()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: SimpleNamespace(id=None)
    app.dependency_overrides[richiedi_admin] = lambda: SimpleNamespace(id=None)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_scritture_passate_a_v5(client):
    """Import Welcome, correzioni, eliminazioni, escluse, dati di test e Maturato rispondono 410 con il rimando."""
    chiamate = [
        client.post("/prenotazioni-cancellate/import", params={"anno": 2030},
                    files={"file": ("x.csv", b"a;b", "text/csv")}),
        client.delete("/prenotazioni-cancellate/import/1", params={"conferma": True}),
        client.put("/prenotazioni-cancellate/1", json={}),
        client.delete("/prenotazioni-cancellate/1", params={"conferma": True}),
        client.delete("/prenotazioni-cancellate/escluse/1", params={"conferma": True}),
        client.delete("/prenotazioni-cancellate/admin/test-data"),
        client.put("/forecast/maturato", json={}),
        client.delete("/forecast/maturato/1"),
    ]
    for r in chiamate:
        assert r.status_code == 410, (r.request.url, r.text)
        assert "hotelos5.kmdimare-hub.com/m/forecast" in r.json()["detail"]


def test_letture_restano(client):
    assert client.get("/prenotazioni-cancellate/import/storico").status_code == 200
    assert client.get("/prenotazioni-cancellate/escluse").status_code == 200
    assert client.get("/prenotazioni-cancellate/report", params={"anno": 2030}).status_code == 200
    assert client.get("/forecast/maturato", params={"anno": 2030}).status_code == 200
