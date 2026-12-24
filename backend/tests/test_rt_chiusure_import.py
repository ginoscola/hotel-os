"""Cassa e chiusure RT sono passate a HotelOS v5 il 24/12/2026: qui le scritture rispondono 410 con il rimando e non
cambiano i dati, le letture restano. Import CORRISP.xml, lettura dalla stampante e movimenti si provano in v5
(`tests/test_corrispettivi_rt_cassa.py`); il parser XML resta provato in `test_corrisp_xml_parser.py`."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth import richiedi_utente_attivo
from app.database import Base, get_db
from app.main import app
from app.models.corrispettivi import CassaMovimento, RtChiusura
from tests._db import TEST_DB_URL


@pytest.fixture(scope='module')
def Sessione():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture
def client(Sessione):
    def _db():
        with Sessione() as db:
            yield db
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: SimpleNamespace(id=None)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def conteggi(Sessione):
    def _conta():
        with Sessione() as db:
            return db.query(RtChiusura).count(), db.query(CassaMovimento).count()
    return _conta


def test_scritture_cassa_e_rt_rispondono_410(client, conteggi):
    prima = conteggi()
    movimento = {'tipo': 'versamento', 'data': '2031-07-10', 'importo': 10}
    chiusura = {'data_chiusura': '2031-07-10', 'rt_code': 'RT1', 'totale_giorno': 10}
    chiamate = [
        client.post('/corrispettivi/cassa/movimenti', json=movimento),
        client.put('/corrispettivi/cassa/movimenti/1', json=movimento),
        client.delete('/corrispettivi/cassa/movimenti/1'),
        client.post('/corrispettivi/rt-chiusure', json=chiusura),
        client.post('/corrispettivi/rt-chiusure/import-xml', params={'rt_code': 'RT1'},
                    files=[('files', ('a-CORRISP.xml', b'<x/>', 'text/xml'))]),
        client.post('/corrispettivi/rt-chiusure/import-da-stampante', json={'rt_code': 'RT1', 'data': '2031-07-10'}),
        client.delete('/corrispettivi/rt-chiusure/1'),
    ]
    for r in chiamate:
        assert r.status_code == 410 and 'hotelos5.kmdimare-hub.com/m/corrispettivi' in r.json()['detail']
    assert conteggi() == prima


def test_letture_cassa_e_rt_restano(client):
    for percorso in ('cassa/riepilogo?anno=2031', 'cassa/movimenti?anno=2031', 'rt-chiusure?mese=7&anno=2031',
                     'rt-chiusure/riepilogo-stagione?anno=2031'):
        assert client.get(f'/corrispettivi/{percorso}').status_code == 200, percorso
