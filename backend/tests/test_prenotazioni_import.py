"""Import "Elenco Prenotazioni" (prenotazioni escluse in fondo): con la tariffa assicurata BeSafe Welcome mette nel Trattamento la descrizione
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
from app.models.prenotazioni import (  # noqa: E402
    PrenotazioneCancellata, PrenotazioneCancellataImport, PrenotazioneEsclusa,
)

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
    db.query(PrenotazioneCancellataImport).filter(
        PrenotazioneCancellataImport.is_test.is_(True), PrenotazioneCancellataImport.nome_file.like("test_besafe_%"),
    ).delete(synchronize_session=False)
    db.query(PrenotazioneEsclusa).filter_by(is_test=True, numero_prenotazione="9902").delete()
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


def _csv_prova(codice: str) -> bytes:
    intestazione = ("Codice prenotazione;Arrivo;Partenza;Risorsa;Pax;Trattamento;Ospite;Agenzia;Voucher;Mercato;"
                    "Canale vendita;Data prenotazione;Data cancellazione;Ubicazione;Totale")
    riga = (f"{codice};10/07/2030;12/07/2030;;2;Bed & Breakfast;Ospite Prova;Agenzia Prova;TEST-BESAFE;Leasure;"
            "Prova;01/11/2029;20/11/2029;CLUB HOTEL;100,00")
    return f"{intestazione}\n{riga}\n".encode("utf-8")


def _importa(client, nome: str, codice: str) -> dict:
    r = client.post(
        "/prenotazioni-cancellate/import",
        params={"anno": 2030, "tipo": "disdetta", "is_test": True},
        files={"file": (nome, _csv_prova(codice), "text/csv")},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_prenotazione_eliminata_resta_esclusa_finche_non_ripristinata(client, sessione):
    db = sessione()
    try:
        assert _importa(client, "test_besafe_esclusa_1.csv", "9902")["n_inserite"] == 1
        riga = db.query(PrenotazioneCancellata).filter_by(is_test=True, numero_prenotazione="9902").one()

        r = client.delete(f"/prenotazioni-cancellate/{riga.id}", params={"conferma": True})
        assert r.json()["esclusa"] is True

        esito = _importa(client, "test_besafe_esclusa_2.csv", "9902")
        assert (esito["n_inserite"], esito["n_escluse"]) == (0, 1)

        escluse = client.get("/prenotazioni-cancellate/escluse", params={"is_test": True}).json()
        esclusa = next(e for e in escluse if e["numero_prenotazione"] == "9902")
        assert esclusa["hotel_code"] == "CLB" and esclusa["importo"] == 100.0
        assert client.delete(f"/prenotazioni-cancellate/escluse/{esclusa['id']}",
                             params={"conferma": True}).status_code == 200

        esito = _importa(client, "test_besafe_esclusa_3.csv", "9902")
        assert (esito["n_inserite"], esito["n_escluse"]) == (1, 0)
    finally:
        db.close()
