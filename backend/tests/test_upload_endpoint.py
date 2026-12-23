"""Import Revenue passato a HotelOS v5 il 23/12/2026: gli endpoint di caricamento e dei dati di test rispondono 410
con il rimando. I casi dell'import (contatori, anomalie, idempotenza, stagioni, file invertiti) sono in v5,
`backend/tests/test_revenue_import.py`, verificati identici a questa versione sui file veri prima del passaggio."""

from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.main import app


@pytest.fixture
def client():
    finto = SimpleNamespace(id=None, ruolo="admin")
    app.dependency_overrides[richiedi_admin] = lambda: finto
    app.dependency_overrides[richiedi_utente_attivo] = lambda: finto
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.parametrize("metodo,url", [
    ("post", "/upload/coppia/CLB"), ("post", "/upload/bulk"),
    ("get", "/admin/test-stats"), ("delete", "/admin/test-data"),
])
def test_import_revenue_spostato_in_v5(client, metodo, url):
    r = getattr(client, metodo)(url)
    assert r.status_code == 410
    assert "hotelos5.kmdimare-hub.com/m/revenue/import" in r.json()["detail"]
