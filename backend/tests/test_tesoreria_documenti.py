"""Test dei documenti fiscali della Tesoreria: riconoscimento e lettura (PDF finti con reportlab, valori sintetici),
proposta, conferma con inserimento nei Dati fiscali, archivio, doppioni, spunta delle attività, lettura di Claude."""
import io
import os
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.testclient import TestClient

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import Base, get_db
from app.main import app
from app.models.attivita import AttivitaFatta
from app.routers.tesoreria_documenti import imposta_lettura
from app.routers.tesoreria_impegni import leggi_parametri, scrivi_parametri
from app.services.tesoreria_documenti_parser import leggi_documento
from tests._db import TEST_DB_URL

ADMIN = SimpleNamespace(id=None, ruolo="admin")
ANNO = date.today().year - 1          # anno d'imposta delle dichiarazioni presentate quest'anno
PRES = date(ANNO + 1, 3, 2)


def _pdf(righe, scaricato="Data: 01/01/2030 - Ore: 10:00:00 - Utente: 00000000000", soggetto="KM DI MARE SRL"):
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for r in [scaricato, f"Soggetto: {soggetto} ( 00000000000 )", *righe]:
        c.drawString(40, y, r)
        y -= 14
    c.save()
    return buf.getvalue()


def _ident(pres=PRES):
    return f"Identificativo dichiarazione: 12345678901 - 0000001 del {pres.day}/{pres.month}/{pres.year}"


def _iva(credito="10.000,00", vl39=None, integrativa="", pres=PRES, **kw):
    return _pdf([_ident(pres), f"MODELLO IVA {ANNO + 1}", f"Periodo d’imposta {ANNO}",
                 f"DICHIARAZIONE Correttiva nei termini Dichiarazione integrativa {integrativa}".rstrip(),
                 "VL32 IVA A DEBITO ,00", f"VL33 IVA A CREDITO {credito}",
                 "VL37 Credito ceduto da società di gestione del risparmio ai sensi dell’art. 8 ,00",
                 f"VL39 TOTALE IVA A CREDITO (VL33 - VL37) {vl39 or credito}"], **kw)


def _redditi_rn(rn17="1.200,00", rn9="1.200,00", **kw):
    return _pdf([_ident(), f"PERIODO D’IMPOSTA {ANNO}", "SOCIETÀ DI CAPITALI REDDITI", str(ANNO + 1), "QUADRO RN",
                 f"RN9 Imposta corrispondente al reddito imponibile {rn9}",
                 "RN16 Totale crediti e ritenute (somma dei righi da RN12 a RN15) ,00",
                 f"RN17 IRES dovuta o differenza a favore del contribuente {rn17}"], **kw)


def _irap(ir21="2.000", **kw):
    return _pdf([_ident(), f"PERIODO D’IMPOSTA {ANNO}", "SOCIETÀ DI CAPITALI", "QUADRO IR",
                 f"IR21 Totale imposta {ir21}", "determinata nei quadri ,00", "IR26 Importo a debito 100"], **kw)


# ── Lettura ────────────────────────────────────────────────────────────────────

def test_lettura_dichiarazioni():
    d = leggi_documento(_iva())
    assert (d.tipo, d.sicuro, d.anno_imposta, d.data_presentazione) == ("iva", True, ANNO, PRES)
    assert d.valori["credito_iva"] == "10000.00" and d.valori["tipo_dichiarazione"] == "ordinaria"
    assert leggi_documento(_iva(integrativa="1")).valori["tipo_dichiarazione"] == "integrativa"
    d = leggi_documento(_redditi_rn())
    assert (d.tipo, d.quadro, d.valori) == ("redditi_sc", "RN", {"ires": "1200.00"})
    d = leggi_documento(_irap())
    assert (d.tipo, d.quadro, d.valori, d.sicuro) == ("irap", "IR", {"irap": "2000.00"}, True)
    altro = leggi_documento(_pdf([_ident(), f"PERIODO D’IMPOSTA {ANNO}", "SOCIETÀ DI CAPITALI REDDITI", "QUADRO RF"]))
    assert altro.sicuro and altro.quadro == "RF" and altro.valori == {}


def test_lettura_non_sicura_o_sconosciuta():
    assert not leggi_documento(_iva(vl39="9.000,00")).sicuro                  # VL39 ≠ VL33 − VL37
    d = leggi_documento(_redditi_rn(rn17="1.100,00"))                          # RN17 ≠ RN9 − RN16
    assert not d.sicuro and "RN17" in d.motivo and d.valori == {}
    assert not leggi_documento(_irap(ir21="50")).sicuro                         # IR26 > IR21
    assert leggi_documento(_pdf(["Fattura n. 1"])).tipo == "sconosciuto"
    assert "testo" in leggi_documento(canvas_vuoto()).motivo
    assert "intestato" in leggi_documento(_iva(soggetto="ALTRA SOCIETA SRL")).motivo


def canvas_vuoto():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_firma_uguale_per_scaricamenti_diversi():
    a, b = _redditi_rn(), _redditi_rn(scaricato="Data: 02/02/2031 - Ore: 11:11:11 - Utente: 00000000000")
    assert a != b and leggi_documento(a).firma == leggi_documento(b).firma


# ── API ────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def engine():
    e = create_engine(TEST_DB_URL)
    Base.metadata.create_all(e)
    yield e
    Base.metadata.drop_all(e)
    e.dispose()


@pytest.fixture(scope="module")
def Sessione(engine):
    return sessionmaker(bind=engine)


@pytest.fixture(scope="module")
def client(Sessione, tmp_path_factory):
    os.environ["TESORERIA_DIR"] = str(tmp_path_factory.mktemp("tesoreria"))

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
    os.environ.pop("TESORERIA_DIR", None)


@pytest.fixture(autouse=True)
def pulisci(engine):
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_documenti_fiscali, tesoreria_impegni, attivita_fatte, app_config, "
                          "module_permissions, modules RESTART IDENTITY CASCADE"))
        conn.execute(text("INSERT INTO modules (code, name, ordine, attivo) VALUES ('tesoreria', 'TESORERIA', 30, true)"))
        conn.execute(text("INSERT INTO module_permissions (module_code, ruolo, puo_vedere, puo_modificare, puo_importare) "
                          "VALUES ('tesoreria', 'admin', true, true, true)"))


def _carica(client, *files):
    r = client.post("/tesoreria/documenti-fiscali",
                    files=[("files", (n, c, "application/pdf")) for n, c in files])
    assert r.status_code == 200, r.text
    return r.json()


def _parametri(client, **extra):
    corpo = {"orizzonte": f"{ANNO + 2}-12-31", **extra}
    assert client.put("/tesoreria/impegni/parametri", json=corpo).status_code == 200


def test_redditi_e_irap_confermati_archiviati_e_attivita_spuntata(client, Sessione):
    _parametri(client, imposte={"ires": {str(ANNO): 900}, "irap": {}})
    r = _carica(client, ("760_x.pdf", _redditi_rn()), ("IRA_x.pdf", _irap()))
    assert [c["stato"] for c in r["caricati"]] == ["da_confermare", "da_confermare"]
    lista = client.get("/tesoreria/documenti-fiscali").json()
    rn = next(d for d in lista["da_confermare"] if d["tipo"] == "redditi_sc")
    assert rn["proposta"]["inserisce"] and rn["proposta"]["righe"][0]["prima"] == "900,00 €"
    assert client.get("/tesoreria/documenti-fiscali/riepilogo").json() == {"da_confermare": 2, "da_verificare": 0}

    for d in lista["da_confermare"]:
        assert client.post(f"/tesoreria/documenti-fiscali/{d['id']}/conferma").status_code == 200
    p = client.get("/tesoreria/impegni/parametri").json()
    assert p["imposte"]["ires"][str(ANNO)] == 1200 and p["imposte"]["irap"][str(ANNO)] == 2000
    archivio = client.get("/tesoreria/documenti-fiscali").json()["archivio"]
    assert {Path(d["percorso"]).name for d in archivio} == {f"RedditiSC_{ANNO + 1}_anno{ANNO}_RN.pdf",
                                                           f"IRAP_{ANNO + 1}_anno{ANNO}.pdf"}
    assert all((Path(os.environ["TESORERIA_DIR"]) / d["percorso"]).exists() for d in archivio)
    irap = next(d for d in archivio if d["tipo"] == "irap")
    assert irap["esito"]["inserito"]
    # l'attività si chiude con il secondo dei due (servono sia il quadro RN sia l'IRAP)
    assert sorted(bool(d["esito"]["attivita"]) for d in archivio) == [False, True]
    db = Sessione()
    assert db.query(AttivitaFatta).filter(AttivitaFatta.codice == "redditi").count() == 1
    db.close()

    # stesso documento scaricato un altro giorno: doppione, non caricato
    r = _carica(client, ("copia.pdf", _redditi_rn(scaricato="Data: 05/05/2031 - Ore: 09:00:00 - Utente: 0")))
    assert r["caricati"] == [] and "uguale" in r["doppioni"][0]["motivo"]
    # archiviati: non si eliminano
    assert client.delete(f"/tesoreria/documenti-fiscali/{irap['id']}").status_code == 400


def test_valore_gia_presente_solo_archivio(client):
    _parametri(client, imposte={"ires": {str(ANNO): 1200}, "irap": {}})
    _carica(client, ("rn.pdf", _redditi_rn()))
    d = client.get("/tesoreria/documenti-fiscali").json()["da_confermare"][0]
    assert not d["proposta"]["inserisce"] and "già presente" in d["proposta"]["nota"]


def _scrivi_crediti(Sessione, crediti, aggiornamenti):
    db = Sessione()
    p = leggi_parametri(db)
    p.update(orizzonte=f"{ANNO + 2}-12-31", crediti_iva=crediti, credito_iva_aggiornamenti=aggiornamenti)
    scrivi_parametri(db, p)
    db.commit()
    db.close()


def test_iva_sostituisce_i_crediti_e_integrativa_supera(client, Sessione):
    # residuo aggiornato prima della presentazione: la dichiarazione va applicata
    _scrivi_crediti(Sessione, [{"importo": 3000, "disponibile_dal": f"{ANNO}-01-01"},
                               {"importo": 8000, "disponibile_dal": f"{ANNO + 1}-04-16",
                                "anticipabile_dal": f"{ANNO + 1}-01-01"}], [f"{ANNO + 1}-02-01"])
    _carica(client, ("iva.pdf", _iva()))
    d = client.get("/tesoreria/documenti-fiscali").json()["da_confermare"][0]
    assert d["proposta"]["inserisce"]
    client.post(f"/tesoreria/documenti-fiscali/{d['id']}/conferma")
    crediti = client.get("/tesoreria/impegni/parametri").json()["crediti_iva"]
    assert crediti == [{"importo": 10000.0, "disponibile_dal": (PRES + timedelta(days=10)).isoformat(),
                        "anticipabile_dal": f"{ANNO + 1}-01-01"}]
    # una dichiarazione precedente dello stesso anno, caricata dopo: superata
    _carica(client, ("iva_vecchia.pdf", _iva(credito="9.000,00", pres=PRES - timedelta(days=20))))
    d = client.get("/tesoreria/documenti-fiscali").json()["da_confermare"][0]
    assert not d["proposta"]["inserisce"] and "Superata" in d["proposta"]["nota"]


def test_iva_gia_considerata_dal_residuo(client, Sessione):
    _scrivi_crediti(Sessione, [{"importo": 500, "disponibile_dal": f"{ANNO + 1}-01-01"}],
                    [(PRES + timedelta(days=40)).isoformat()])
    _carica(client, ("iva.pdf", _iva()))
    d = client.get("/tesoreria/documenti-fiscali").json()["da_confermare"][0]
    assert not d["proposta"]["inserisce"] and "Già considerata" in d["proposta"]["nota"]


def test_da_verificare_lettura_di_claude_e_archivio_manuale(client, Sessione):
    r = _carica(client, ("scansione.pdf", canvas_vuoto()), ("strano.pdf", _pdf(["Fattura n. 1"])))
    assert [c["stato"] for c in r["caricati"]] == ["da_verificare", "da_verificare"]
    assert client.get("/tesoreria/documenti-fiscali/riepilogo").json()["da_verificare"] == 2
    scan, strano = r["caricati"][0]["id"], r["caricati"][1]["id"]

    db = Sessione()
    imposta_lettura(db, scan, tipo="irap", anno_imposta=ANNO, quadro="IR", valori={"irap": "777.00"},
                    data_presentazione=PRES, descrizione=f"IRAP {ANNO + 1} (anno {ANNO})")
    db.commit()
    db.close()
    d = next(x for x in client.get("/tesoreria/documenti-fiscali").json()["da_confermare"] if x["id"] == scan)
    assert "Claude" in d["motivo"] and d["proposta"]["righe"][0]["dopo"] == "777,00 €"

    assert client.post(f"/tesoreria/documenti-fiscali/{strano}/archivia", json={"nota": "non serve"}).status_code == 200
    a = client.get("/tesoreria/documenti-fiscali").json()["archivio"][0]
    assert a["esito"]["nota"] == "non serve" and a["percorso"].startswith("documenti_fiscali/altri/")
    assert client.delete(f"/tesoreria/documenti-fiscali/{scan}").status_code == 200
    assert client.get(f"/tesoreria/documenti-fiscali/{a['id']}/file").status_code == 200
