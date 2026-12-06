"""Test import estratti conto delle carte (Tesoreria v4.46.0): lettore dei tre formati (American Express, Carta BCC,
prepagata TASCA) su testi sintetici, controllo di quadratura, testo di un PDF generato, API anteprima/conferma con
saldo alla chiusura, sostituzione dei saldi manuali, doppioni ed eliminazione. Nessun dato reale.
"""
import io
import os
import sys
from datetime import date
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
from app.routers import tesoreria_carte  # noqa: E402
from app.services.tesoreria_carte_parser import ErroreCarta, leggi_estratto, leggi_pdf  # noqa: E402
from app.services.tesoreria_carte_parser import testo_pdf as estrai_testo  # noqa: E402

from tests._db import TEST_DB_URL  # noqa: E402

AMEX = """American Express
Estratto conto xxxx-xxxxxx-12345 06.03.2026 06.02.2026
100,00 - 135,00 + 235,50 = 200,50 200,50 EUR
L'importo sarà addebitato salvo buon fine il 27.03.2026
Operazioni contabilizzate nel periodo 07.02.2026 - 06.03.2026
07.02.26 08.02.26 ADDEBITO IN C/C SALVO BUON FINE 100,00
CR
10.02.26 11.02.26 FORNITORE ALFA SRL 200,00
12.02.26 13.02.26 FORNITORE BETA 30,00
CR
15.02.26 16.02.26 SERVIZIO ESTERO 22,00 20,00
18.02.26 18.02.26 RIMBORSO GAMMA 5,00 CR
06.03.26 06.03.26 IMPOSTA DI BOLLO 2,00
06.03.26 06.03.26 QUOTA ASSOCIATIVA MENSILE 13,50
"""

BCC = """Carta BCC - Numia S.p.A.
2 288//0033//22002266
SALDO PRECEDENTE A VS. DEBITO 50,00
01/03/2026 28/02/2026 ADDEBITO IN C/C -50,00
28/03/2026 28/03/2026 IMPOSTA DI BOLLO 2,00
SALDO ATTUALE A VS. DEBITO 177,30
Valuta: 26/04/2026
Carta Numero: 5582 **** **** 1111
Nominativo: ROSSI MARIO
03/03/2026 04/03/2026 NEGOZIO UNO 100,00
SERVIZIO ONLINE SAN FRANCISCO CA
05/03/2026 06/03/2026 18,50
20,00 USD
05/03/2026 06/03/2026 COMMISSIONE DI CONVERSIONE VALUTARIA 0,30
TOTALE OPERAZIONI 118,80
Carta Numero: 5582 **** **** 2222
Nominativo: ROSSI ANNA
10/03/2026 11/03/2026 NEGOZIO DUE 56,50
TOTALE OPERAZIONI 56,50
"""

TASCA = """Lista Movimenti
Numero Carta 522675******9999
02/06/2026 03/06/2026 RICARICA DA HB BANCA COLLOCATRICE 10:00:00 500.00 500.00 -1.00 EUR
05/06/2026 05/06/2026 SUPERMERCATO 12:30:15 -45.20 -45.20 0.00 EUR
05/06/2026 05/06/2026 SUPERMERCATO 18:00:00 -45.20 -45.20 0.00 EUR
"""
TASCA_LUGLIO = TASCA + "02/07/2026 02/07/2026 FERRAMENTA 09:15:00 -12.00 -12.00 0.00 EUR\n"


# ── Lettore ─────────────────────────────────────────────────────────────────────

def test_amex():
    e = leggi_estratto(AMEX)
    assert (e.formato, e.numero_carta, e.data_chiusura) == ("amex", "12345", date(2026, 3, 6))
    assert (e.periodo_da, e.data_addebito, e.importo_dovuto) == (date(2026, 2, 7), date(2026, 3, 27), D("200.50"))
    assert e.controllo["ok"] and e.controllo["letto"] == D("200.50")
    per_desc = {r.descrizione: r for r in e.righe}
    assert "ADDEBITO IN C/C SALVO BUON FINE" not in per_desc          # pagamento dell'estratto precedente
    assert per_desc["FORNITORE BETA"].importo == D("-30.00")           # CR sulla riga dopo
    assert per_desc["RIMBORSO GAMMA"].importo == D("-5.00")            # CR sulla stessa riga
    assert (per_desc["SERVIZIO ESTERO"].importo, per_desc["SERVIZIO ESTERO"].importo_valuta) == (D("20.00"),
                                                                                                D("22.00"))
    assert per_desc["IMPOSTA DI BOLLO"].tipo == "costo" and per_desc["QUOTA ASSOCIATIVA MENSILE"].tipo == "costo"
    assert per_desc["FORNITORE ALFA SRL"].tipo == "spesa"


def test_amex_non_quadra():
    e = leggi_estratto(AMEX.replace("FORNITORE ALFA SRL 200,00", "FORNITORE ALFA SRL 210,00"))
    assert not e.controllo["ok"] and e.controllo["letto"] - e.controllo["atteso"] == D("10.00")


def test_bcc():
    e = leggi_estratto(BCC)
    assert (e.formato, e.data_chiusura, e.data_addebito, e.importo_dovuto) == (
        "bcc", date(2026, 3, 28), date(2026, 4, 26), D("177.30"))
    assert e.controllo["ok"], e.controllo
    assert e.numero_carta == "1111 ROSSI MARIO, 2222 ROSSI ANNA"
    bollo = next(r for r in e.righe if r.descrizione == "IMPOSTA DI BOLLO")
    assert (bollo.tipo, bollo.carta) == ("costo", None)
    estera = next(r for r in e.righe if r.valuta)
    assert (estera.descrizione, estera.importo, estera.importo_valuta, estera.valuta, estera.carta) == (
        "SERVIZIO ONLINE SAN FRANCISCO CA", D("18.50"), D("20.00"), "USD", "1111 ROSSI MARIO")
    assert next(r for r in e.righe if r.descrizione.startswith("COMMISSIONE")).tipo == "costo"
    assert not any("ADDEBITO" in r.descrizione for r in e.righe)


def test_bcc_totale_carta_sbagliato():
    e = leggi_estratto(BCC.replace("TOTALE OPERAZIONI 56,50", "TOTALE OPERAZIONI 60,00"))
    assert not e.controllo["ok"] and "2222 ROSSI ANNA" in e.controllo["dettaglio"]


def test_tasca():
    e = leggi_estratto(TASCA)
    assert (e.formato, e.numero_carta, e.controllo, e.data_chiusura) == ("tasca", "9999", None, None)
    assert [(r.tipo, r.importo) for r in e.righe] == [
        ("ricarica", D("-500.00")), ("costo", D("1.00")), ("spesa", D("45.20")), ("spesa", D("45.20"))]
    assert e.righe[2].descrizione == "SUPERMERCATO"
    assert len({r.impronta for r in e.righe}) == 4                     # stessa spesa due volte: ore diverse
    assert e.avvisi


def test_impronte_stabili_tra_file():
    a, b = leggi_estratto(TASCA), leggi_estratto(TASCA_LUGLIO)
    assert {r.impronta for r in a.righe} < {r.impronta for r in b.righe}


def test_formato_sconosciuto():
    with pytest.raises(ErroreCarta):
        leggi_estratto("Estratto conto di un'altra banca\n01/01/2026 qualcosa 10,00")


def _pdf(testo: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for riga in testo.splitlines():
        c.drawString(40, y, riga)
        y -= 14
    c.save()
    return buf.getvalue()


def test_pdf_generato():
    assert "Lista Movimenti" in estrai_testo(_pdf(TASCA))
    assert len(leggi_pdf(_pdf(TASCA)).righe) == 4
    with pytest.raises(ErroreCarta):
        estrai_testo(b"non sono un pdf")


# ── API ─────────────────────────────────────────────────────────────────────────

ADMIN = SimpleNamespace(id=None, ruolo="admin")


@pytest.fixture(scope="module")
def test_engine():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="module")
def client(test_engine, tmp_path_factory):
    os.environ["TESORERIA_DIR"] = str(tmp_path_factory.mktemp("tesoreria"))
    Sessione = sessionmaker(bind=test_engine)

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
def pulisci(test_engine, monkeypatch):
    # i "PDF" dei test API sono il testo stesso: il lettore dei PDF è provato a parte
    monkeypatch.setattr(tesoreria_carte, "leggi_pdf", lambda contenuto: leggi_estratto(contenuto.decode()))
    with test_engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE tesoreria_carte_spese, tesoreria_carte_import, tesoreria_saldi, tesoreria_conti, "
            "module_permissions, modules RESTART IDENTITY CASCADE"))
        conn.execute(text("INSERT INTO modules (code, name, ordine, attivo) VALUES ('tesoreria', 'TESORERIA', 30, true)"))
        conn.execute(text("INSERT INTO module_permissions (module_code, ruolo, puo_vedere, puo_modificare, "
                          "puo_importare) VALUES ('tesoreria', 'admin', true, true, true)"))
        conn.execute(text("""
            INSERT INTO tesoreria_conti (codice, nome, tipo, ha_import, ordine, formato_estratto) VALUES
            ('AMEX', 'American Express', 'carta_credito', false, 1, 'amex'),
            ('TASCA', 'Prepagata', 'prepagata', false, 2, 'tasca')
        """))


def _anteprima(client, testo, nome="estratto.pdf"):
    return client.post("/tesoreria/carte/import/anteprima", files={"file": (nome, testo.encode(), "application/pdf")})


def _importa(client, testo, nome="estratto.pdf"):
    r = _anteprima(client, testo, nome)
    assert r.status_code == 200, r.text
    return client.post("/tesoreria/carte/import/conferma", json={"token": r.json()["token"]})


def _saldi(test_engine):
    with test_engine.begin() as conn:
        return conn.execute(text("SELECT data, saldo, origine, carte_import_id FROM tesoreria_saldi s JOIN "
                                 "tesoreria_conti c ON c.id = s.conto_id WHERE c.codice = 'AMEX' ORDER BY data")).all()


def test_api_amex_saldo_e_sostituzione(client, test_engine):
    with test_engine.begin() as conn:      # saldi manuali: alla chiusura, pochi giorni dopo, e del mese prima
        conn.execute(text("INSERT INTO tesoreria_saldi (conto_id, data, saldo, origine) SELECT id, d, 1, 'manuale' "
                          "FROM tesoreria_conti, (VALUES (DATE '2026-03-06'), (DATE '2026-03-10'), "
                          "(DATE '2026-02-06')) v(d) WHERE codice = 'AMEX'"))
    r = _anteprima(client, AMEX)
    j = r.json()
    assert r.status_code == 200 and j["conto"]["codice"] == "AMEX" and j["n_nuove"] == 6
    assert j["controllo"]["ok"] and j["importo_dovuto"] == 200.5
    assert [s["data"] for s in j["saldi_sostituiti"]] == ["2026-03-06", "2026-03-10"]
    c = client.post("/tesoreria/carte/import/conferma", json={"token": j["token"]})
    assert c.status_code == 200, c.text
    assert c.json()["saldi_sostituiti"] == 2
    assert [(s.data, s.saldo, s.origine) for s in _saldi(test_engine)] == [
        (date(2026, 2, 6), D("1.00"), "manuale"), (date(2026, 3, 6), D("200.50"), "import")]
    spese = client.get("/tesoreria/carte/spese", params={"tipo": "spesa"}).json()
    assert {s["descrizione"] for s in spese} == {"FORNITORE ALFA SRL", "FORNITORE BETA", "SERVIZIO ESTERO",
                                                 "RIMBORSO GAMMA"}
    # stesso file di nuovo: l'anteprima lo segnala, la conferma risponde 409
    r2 = _anteprima(client, AMEX)
    assert r2.json()["gia_importato"] and r2.json()["n_gia_presenti"] == 6
    assert client.post("/tesoreria/carte/import/conferma", json={"token": r2.json()["token"]}).status_code == 409
    # un saldo dell'estratto non si modifica a mano
    conto_id = client.get("/tesoreria/carte/import").json()[0]["conto_id"]
    assert client.post("/tesoreria/saldi", json={"conto_id": conto_id, "data": "2026-03-06",
                                                 "saldo": 5}).status_code == 409
    # file originale ed eliminazione
    storico = client.get("/tesoreria/carte/import").json()
    assert len(storico) == 1 and storico[0]["ha_file"] and storico[0]["n_collegate"] == 6
    imp_id = storico[0]["id"]
    assert client.get(f"/tesoreria/carte/import/{imp_id}/file").content == AMEX.encode()
    assert client.delete(f"/tesoreria/carte/import/{imp_id}").status_code == 400
    d = client.delete(f"/tesoreria/carte/import/{imp_id}", params={"conferma": True}).json()
    assert (d["righe_eliminate"], d["saldi_eliminati"]) == (6, 1)
    assert client.get("/tesoreria/carte/spese").json() == []


def test_api_prepagata_liste_sovrapposte(client, test_engine):
    assert _importa(client, TASCA, "giugno.pdf").json()["n_nuove"] == 4
    c = _importa(client, TASCA_LUGLIO, "luglio.pdf").json()
    assert (c["n_nuove"], c["n_gia_presenti"], c["saldo_scritto"]) == (1, 4, None)
    assert len(client.get("/tesoreria/carte/spese").json()) == 5
    with test_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM tesoreria_saldi")).scalar() == 0


def test_api_errori(client):
    assert _anteprima(client, "file qualsiasi").status_code == 400
    r = _anteprima(client, AMEX.replace("FORNITORE ALFA SRL 200,00", "FORNITORE ALFA SRL 210,00"))
    assert r.status_code == 400 and "non quadra" in r.json()["detail"]
    r = _anteprima(client, BCC)                 # nessun conto con formato 'bcc'
    assert r.status_code == 400 and "bcc" in r.json()["detail"]
    assert client.post("/tesoreria/carte/import/conferma", json={"token": "0" * 32}).status_code == 410


# ── Attribuzione ai fornitori (passo 2) ─────────────────────────────────────────

def _spesa(i, giorno, descrizione, importo, tipo="spesa"):
    return SimpleNamespace(id=i, data_operazione=giorno, descrizione=descrizione, importo=D(importo), tipo=tipo)


def _fc(impronta, piva, nome, giorno, *importi):
    from app.services.tesoreria_carte_attribuzione import FatturaCandidata
    return FatturaCandidata(impronta, piva, nome, giorno, frozenset(D(i) for i in importi))


def test_nome_carta():
    from app.services.tesoreria_carte_attribuzione import nome_carta
    assert nome_carta("GOOGLE*ADS5800572242 GO CC GOOGLE.COM") == nome_carta("GOOGLE *ADS111 GO CC GOOGLE.COM")
    assert nome_carta("FACEBK *6CCCRBVV72 FACEBOOK.COM") == nome_carta("FACEBK *W5DH59RB82 FACEBOOK.COM") \
        == "FACEBK FACEBOOK"
    assert nome_carta("C C MISANO ADRIAT ITA") == "CC MISANO ADRIAT ITA"
    assert nome_carta("LIDL 1365 CATTOLICA ITA") == "LIDL CATTOLICA ITA"


def test_attribuzione_regole():
    from app.services.tesoreria_carte_attribuzione import attribuisci
    g = date(2026, 3, 10)
    fatture = [_fc("F1", "111", "Market Srl", date(2026, 3, 12), "45.20"),
               _fc("F2", "222", "Meta Platforms", date(2026, 3, 11), "500.00"),
               _fc("F3", "333", "Pubblicita Rossi", date(2026, 3, 11), "500.00"),
               _fc("F4", "444", "Ferramenta Bianchi", date(2026, 3, 1), "30.00"),
               _fc("F5", "555", "Doppio Uno", date(2026, 3, 11), "77.00"),
               _fc("F6", "666", "Doppio Due", date(2026, 3, 12), "77.00")]
    nomi = {"111": "Market Srl", "222": "Meta Platforms", "333": "Pubblicita Rossi", "444": "Ferramenta Bianchi",
            "777": "OpenAI LLC"}
    spese = [_spesa(1, g, "SUPERMERCATO 123", "45.20"),            # importo: una sola fattura nella finestra
             _spesa(2, g, "GOOGLE*ADS99 GOOGLE.COM", "500.00"),     # tondo senza nome simile: nessuna fattura
             _spesa(3, g, "FACEBK *X1 META PLATFORMS", "500.00"),   # tondo con nome simile: Meta
             _spesa(4, g, "FERR BIANCHI", "30.00"),                 # fattura 9 giorni prima: fuori finestra (−3)
             _spesa(5, g, "QUALCOSA", "77.00"),                     # due fatture di pari importo: nessuna
             _spesa(6, g, "OPENAI LLC SAN FRANCISCO", "20.00"),     # nome del fornitore
             _spesa(7, g, "BAR SPORT", "3.50"),                     # nome imparato: scontrino
             _spesa(8, g, "NEGOZIO", "45.20"),                      # scelta a mano
             _spesa(9, g, "IMPOSTA DI BOLLO", "2.00", tipo="costo")]
    a = attribuisci(spese, fatture, nomi, {8: "444"}, {"BAR SPORT": None})
    assert (a[1].piva, a[1].regola, a[1].fattura) == ("111", "importo", "F1")
    assert (a[2].piva, a[2].regola) == (None, None)
    assert (a[3].piva, a[3].regola, a[3].fattura) == ("222", "importo", "F2")
    assert (a[4].piva, a[4].regola) == ("444", "nome_fornitore") and a[4].fattura is None
    assert (a[5].piva, a[5].regola) == (None, None)
    assert (a[6].piva, a[6].regola) == ("777", "nome_fornitore")
    assert (a[7].piva, a[7].regola) == (None, "nome")
    assert (a[8].piva, a[8].regola, a[8].fattura) == ("444", "manuale", None)   # F1 già pagata dalla spesa 1
    assert 9 not in a


def test_una_fattura_pagata_da_una_spesa_sola():
    from app.services.tesoreria_carte_attribuzione import attribuisci
    f = [_fc("F1", "111", "Lidl Italia", date(2026, 6, 2), "23.51")]
    spese = [_spesa(1, date(2026, 6, 1), "LIDL 1 CATTOLICA", "23.51"), _spesa(2, date(2026, 6, 3), "LIDL 1 CATTOLICA", "23.51")]
    a = attribuisci(spese, f, {"111": "Lidl Italia"}, {}, {})
    assert a[1].fattura == "F1" and (a[2].piva, a[2].fattura) == (None, None)   # nome diverso: da assegnare


def test_attribuzione_scontrino():
    """Spesa del fornitore senza fattura: scontrino scelto a mano o dal nome «di solito scontrino» (salvo una fattura
    di pari importo nella finestra); "ha la fattura" a mano batte il nome. Una spesa con scontrino non paga fatture."""
    from app.services.tesoreria_carte_attribuzione import attribuisci
    g = date(2026, 6, 17)
    f = [_fc("F1", "111", "Parafarmacia Verdi", date(2026, 6, 18), "12.00"),
         _fc("F2", "222", "Negozio Blu", date(2026, 6, 18), "40.00")]
    spese = [_spesa(1, g, "PARAFARMACIA VERDI ITA", "23.58"),     # nome «di solito scontrino», nessuna fattura
             _spesa(2, g, "PARAFARMACIA VERDI ITA", "12.00"),     # c'è la fattura di pari importo: la paga
             _spesa(3, g, "PARAFARMACIA VERDI ITA", "9.90"),      # a mano: ha la fattura (che arriverà)
             _spesa(4, g, "NEGOZIO BLU", "40.00")]                # a mano scontrino: non paga F2
    nomi = {"PARAFARMACIA VERDI ITA": "111"}
    a = attribuisci(spese, f, {}, {3: "111", 4: "222"}, nomi, {3: False, 4: True},
                    frozenset({"PARAFARMACIA VERDI ITA"}))
    assert (a[1].piva, a[1].scontrino, a[1].fattura) == ("111", True, None)
    assert (a[2].scontrino, a[2].fattura) == (False, "F1")
    assert (a[3].piva, a[3].scontrino) == ("111", False)
    assert (a[4].piva, a[4].scontrino, a[4].fattura) == ("222", True, None)
    assert not attribuisci(spese[:1], f, {}, {}, nomi)[1].scontrino        # senza «di solito scontrino»


def test_tasca_piede_pagina_tagliato():
    e = leggi_estratto(TASCA.rstrip("\n") + " Totale Movimenti 408.60 EUR Lista Autorizzazioni NOTA: testo lungo\n")
    assert e.righe[-1].descrizione == "SUPERMERCATO"


# prepagata con intestazione e piè di pagina completi (v4.50.0): disponibilità, quadratura, autorizzazioni ignorate
TASCA_COMPLETA = ("Numero Carta 522675******9999\nDisponibilità 1,234.56 EUR\nLista Movimenti\n" + TASCA.split("\n", 2)[2]
                  + "Totale Movimenti 408.60 EUR\nLista Autorizzazioni\n"
                  + "06/06/2026 06/06/2026 BAR IN ATTESA 08:00:00 -3.00 -3.00 0.00 EUR\n"
                  + "Totale Autorizzazioni -3.00 EUR\n")


def test_tasca_disponibilita_e_quadratura():
    e = leggi_estratto(TASCA_COMPLETA)
    assert e.disponibilita == D("1234.56") and e.saldo == D("1234.56")
    assert e.data_saldo is None                         # senza la data di creazione del PDF niente saldo
    assert e.controllo["ok"] and e.controllo["letto"] == D("-408.60")
    assert len(e.righe) == 4                            # la spesa in attesa non è un movimento
    assert any("in attesa" in a for a in e.avvisi)
    sbagliata = leggi_estratto(TASCA_COMPLETA.replace("Totale Movimenti 408.60", "Totale Movimenti 400.00"))
    assert not sbagliata.controllo["ok"]


def test_tasca_data_creazione_del_pdf():
    e = leggi_pdf(_pdf(TASCA_COMPLETA.replace("Disponibilità", "Disponibilita")))
    assert e.data_creazione == date.today() and e.data_saldo == date.today()   # reportlab: creato adesso


def test_api_prepagata_scrive_la_disponibilita(client, test_engine, monkeypatch):
    def leggi(contenuto):
        e = leggi_estratto(contenuto.decode())
        e.data_creazione = date(2026, 7, 7)
        return e
    monkeypatch.setattr(tesoreria_carte, "leggi_pdf", leggi)
    with test_engine.begin() as conn:      # saldo a mano dello stesso giorno (sostituito) e del giorno dopo (resta)
        conn.execute(text("INSERT INTO tesoreria_saldi (conto_id, data, saldo, origine) SELECT id, d, 1, 'manuale' "
                          "FROM tesoreria_conti, (VALUES (DATE '2026-07-07'), (DATE '2026-07-08')) v(d) "
                          "WHERE codice = 'TASCA'"))
    a = _anteprima(client, TASCA_COMPLETA).json()
    assert (a["saldo"], a["data_saldo"]) == (1234.56, "2026-07-07")
    assert [x["data"] for x in a["saldi_sostituiti"]] == ["2026-07-07"]
    c = _importa(client, TASCA_COMPLETA).json()
    assert (c["saldo_scritto"], c["data_saldo"], c["saldi_sostituiti"]) == (1234.56, "2026-07-07", 1)
    with test_engine.begin() as conn:
        saldi = conn.execute(text("SELECT data, saldo, origine FROM tesoreria_saldi ORDER BY data")).all()
    assert [(d.isoformat(), float(v), o) for d, v, o in saldi] == [
        ("2026-07-07", 1234.56, "import"), ("2026-07-08", 1.0, "manuale")]
