"""Import "Elenco Prenotazioni": con la tariffa assicurata BeSafe Welcome mette nel Trattamento la descrizione
dell'assicurazione (oltre 100 caratteri). L'import non deve fallire e il testo resta intero. Dati sintetici."""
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
from app.models.prenotazioni import PrenotazioneCancellata, PrenotazioneCancellataImport  # noqa: E402

from tests._db import TEST_DB_URL  # noqa: E402

NOME_FILE = "test_besafe_testi_lunghi.csv"
TRATTAMENTO_LUNGO = (
    "Molti imprevisti avvengono prima della partenza ma anche durante il soggiorno. "
    "Polizza di prova che protegge la vacanza dell'ospite e quella dei suoi cari, testo sintetico."
)
CANALE_LUNGO = "Canale vendita di prova " + "x" * 120


@pytest.fixture(scope="module")
def sessione():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    yield Session
    engine.dispose()


def _pulisci(Session):
    db = Session()
    db.query(PrenotazioneCancellataImport).filter_by(nome_file=NOME_FILE).delete()
    db.query(PrenotazioneCancellata).filter_by(is_test=True, codice_ota="TEST-BESAFE").delete()
    db.commit()
    db.close()


@pytest.fixture(scope="module")
def client(sessione):
    def override_get_db():
        db = sessione()
        try:
            yield db
        finally:
            db.close()

    _pulisci(sessione)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: SimpleNamespace(id=None)
    app.dependency_overrides[richiedi_admin] = lambda: SimpleNamespace(id=None)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    _pulisci(sessione)


def test_import_con_trattamento_besafe(client, sessione):
    intestazione = ("Codice prenotazione;Arrivo;Partenza;Risorsa;Pax;Trattamento;Ospite;Agenzia;Voucher;Mercato;"
                    "Canale vendita;Data prenotazione;Data cancellazione;Ubicazione;Totale")
    riga = (f"9901;02/07/2030;05/07/2030;Z999;2;{TRATTAMENTO_LUNGO};Ospite Prova;Agenzia Prova;TEST-BESAFE;"
            f"Leasure;{CANALE_LUNGO};25/11/2029;;DU PARC;339,00")
    contenuto = f"{intestazione}\n{riga}\n".encode("utf-8")

    r = client.post(
        "/prenotazioni-cancellate/import",
        params={"anno": 2030, "mese": 11, "tipo": "non_disdetta", "is_test": True},
        files={"file": (NOME_FILE, contenuto, "text/csv")},
    )
    assert r.status_code == 200, r.text

    db = sessione()
    salvata = db.query(PrenotazioneCancellata).filter_by(is_test=True, codice_ota="TEST-BESAFE").one()
    assert salvata.trattamento == TRATTAMENTO_LUNGO
    assert salvata.canale_vendita == CANALE_LUNGO
    assert salvata.cancellata is False
    db.close()
