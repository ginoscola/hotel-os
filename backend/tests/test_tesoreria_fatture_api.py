"""Test Tesoreria Fase 5, blocco B: import degli ZIP di fatture ricevute, stato rispetto allo scadenzario Passcom
e alla banca, debiti da registrare per la previsione, calcoli puri di `services/tesoreria_fatture.py`.

Fatture, scadenze Passcom e movimenti bancari inventati, costruiti nei test. DB dedicato, file in cartella temporanea.
"""
import io
import os
import sys
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app.auth import richiedi_admin, richiedi_utente_attivo  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tesoreria import (  # noqa: E402
    TesoreriaCartaImport, TesoreriaCartaSpesa, TesoreriaConto, TesoreriaFornitorePiva, TesoreriaMovimento, TesoreriaScadenza, TesoreriaScadImport,
)
from app.routers.tesoreria_fatture_stato import stato_fatture  # noqa: E402
from app.services.tesoreria_fatture import (  # noqa: E402
    RataXml, compensa_note, giorni_abituali, importo_dovuto, numero_passcom, rate_da_pagare,
)

from tests._db import TEST_DB_URL  # noqa: E402

ADMIN = SimpleNamespace(id=None, ruolo="admin")
VIEWER = SimpleNamespace(id=None, ruolo="viewer")
utente_corrente = {"u": ADMIN}
OGGI = date.today()
KM = "04569190400"


def fattura_xml(piva, nome, numero, data, totale, tipo="TD01", modalita=None, scadenza=None, rata=None,
                paese="IT", collegata=None) -> bytes:
    pagamento = ""
    if modalita or scadenza or rata:
        pagamento = ("<DatiPagamento><CondizioniPagamento>TP02</CondizioniPagamento><DettaglioPagamento>"
                     + (f"<ModalitaPagamento>{modalita}</ModalitaPagamento>" if modalita else "")
                     + (f"<DataScadenzaPagamento>{scadenza}</DataScadenzaPagamento>" if scadenza else "")
                     + f"<ImportoPagamento>{rata or totale}</ImportoPagamento></DettaglioPagamento></DatiPagamento>")
    imponibile = (Decimal(totale) / Decimal("1.22")).quantize(Decimal("0.01"))
    imposta = Decimal(totale) - imponibile
    collegate = (f"<DatiFattureCollegate><IdDocumento>{collegata[0]}</IdDocumento><Data>{collegata[1]}</Data>"
                 "</DatiFattureCollegate>") if collegata else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<p:FatturaElettronica versione="FPR12" xmlns:p="http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2">
<FatturaElettronicaHeader>
<CedentePrestatore><DatiAnagrafici><IdFiscaleIVA><IdPaese>{paese}</IdPaese><IdCodice>{piva}</IdCodice></IdFiscaleIVA>
<Anagrafica><Denominazione>{nome}</Denominazione></Anagrafica></DatiAnagrafici></CedentePrestatore>
<CessionarioCommittente><DatiAnagrafici><IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>{KM}</IdCodice></IdFiscaleIVA>
<Anagrafica><Denominazione>KM Di Mare S.r.l.</Denominazione></Anagrafica></DatiAnagrafici></CessionarioCommittente>
</FatturaElettronicaHeader>
<FatturaElettronicaBody>
<DatiGenerali><DatiGeneraliDocumento><TipoDocumento>{tipo}</TipoDocumento><Divisa>EUR</Divisa><Data>{data}</Data>
<Numero>{numero}</Numero><ImportoTotaleDocumento>{totale}</ImportoTotaleDocumento></DatiGeneraliDocumento>{collegate}</DatiGenerali>
<DatiBeniServizi><DatiRiepilogo><AliquotaIVA>22.00</AliquotaIVA><ImponibileImporto>{imponibile}</ImponibileImporto>
<Imposta>{imposta}</Imposta></DatiRiepilogo></DatiBeniServizi>
{pagamento}
</FatturaElettronicaBody>
</p:FatturaElettronica>""".encode()


def _meta(idfile, nome, ricezione: date) -> bytes:
    coppie = {"idfile": idfile, "dataaccoglienza": f"{ricezione.isoformat()}T10:00:00.000+01:00", "nomefile": nome}
    righe = "".join(f"<metadato><nome>{k}</nome><valore>{v}</valore></metadato>" for k, v in coppie.items())
    return (f'<metadatiFattura xmlns="urn:xml.fatturazione.sogei.it">{righe}</metadatiFattura>').encode()


def zip_fatture(voci) -> bytes:
    """voci: [(idfile, ricezione, xml)]"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for idfile, ricezione, xml in voci:
            nome = f"IT{idfile}_x.xml"
            z.writestr(nome, xml)
            z.writestr(nome + "_metaDato.xml", _meta(idfile, nome, ricezione))
    return buf.getvalue()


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
def client(Sessione, tmp_path_factory):
    os.environ["TESORERIA_DIR"] = str(tmp_path_factory.mktemp("tesoreria"))

    def override_get_db():
        db = Sessione()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[richiedi_utente_attivo] = lambda: utente_corrente["u"]
    app.dependency_overrides[richiedi_admin] = lambda: utente_corrente["u"]
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    os.environ.pop("TESORERIA_DIR", None)


@pytest.fixture(autouse=True)
def pulisci(test_engine):
    utente_corrente["u"] = ADMIN
    with test_engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE tesoreria_fatture_import, tesoreria_fornitori_piva, tesoreria_abbinamenti, "
            "tesoreria_pagate_manuali, tesoreria_fornitori_banca, tesoreria_movimenti, tesoreria_conti, "
            "tesoreria_scadenze, tesoreria_scad_import, tesoreria_estratto_note, tesoreria_estratto_chiusure, tesoreria_carte_nomi, cassa_movimenti, user_module_permissions, module_permissions, modules, users "
            "RESTART IDENTITY CASCADE"))
        conn.execute(text("DELETE FROM app_config WHERE key = 'tesoreria_estratti_apertura'"))
        conn.execute(text("INSERT INTO modules (code, name, ordine, attivo) VALUES ('tesoreria', 'TESORERIA', 30, true)"))
        conn.execute(text("""
            INSERT INTO module_permissions (module_code, ruolo, puo_vedere, puo_modificare, puo_importare)
            VALUES ('tesoreria', 'admin', true, true, true), ('tesoreria', 'viewer', true, false, false)
        """))


def _importa(client, contenuto, nome="fatture.zip"):
    a = client.post("/tesoreria/fatture/anteprima", files={"file": (nome, contenuto, "application/zip")})
    assert a.status_code == 200, a.text
    k = client.post("/tesoreria/fatture/conferma", json={"token": a.json()["token"]})
    assert k.status_code == 200, k.text
    return a.json(), k.json()


def _passcom(Sessione, ultima_registrazione: date, righe):
    """Fotografia Passcom di oggi. righe: [(codice, fornitore, numero, data_doc, importo, scadenza)]"""
    with Sessione() as db:
        imp = TesoreriaScadImport(data_fotografia=OGGI, anno_contabile=OGGI.year, nome_file="s.xml", sha256="x" * 64)
        db.add(imp)
        db.flush()
        for i, (codice, nome, numero, data_doc, importo, scadenza) in enumerate(righe):
            db.add(TesoreriaScadenza(
                import_id=imp.id, chiave=f"{codice}|P{i}|{scadenza}|{importo}", data_scadenza=scadenza,
                tipo_pagamento="BONIFICO", tipo_documento="FR", registro="1", numero_documento=numero,
                data_documento=data_doc, data_registrazione=ultima_registrazione, protocollo=f"P{i}",
                codice_fornitore=codice, fornitore=nome, importo=Decimal(importo)))
        db.commit()


def _uscita(Sessione, giorno: date, importo, controparte, abi="26//11"):
    with Sessione() as db:
        conto = db.query(TesoreriaConto).first()
        if conto is None:
            conto = TesoreriaConto(codice="CC", nome="Conto", tipo="conto", iban="IT00X0000000000000000000001")
            db.add(conto)
            db.flush()
        db.add(TesoreriaMovimento(conto_id=conto.id, data_contabile=giorno, importo=Decimal(importo),
                                  descrizione=f"Bonifico a {controparte}", controparte=controparte, causale_abi=abi,
                                  impronta=f"H:{controparte}{giorno}{importo}"))
        db.commit()


def _stati(client):
    return {f["numero"]: f["stato"] for f in client.get("/tesoreria/fatture", params={"per_pagina": 500}).json()["fatture"]}


# ── Import ─────────────────────────────────────────────────────────────────────

def test_import_salva_fatture_iva_e_rate_e_riconosce_i_doppioni(client, Sessione):
    ieri = OGGI - timedelta(days=1)
    z = zip_fatture([
        ("1", ieri, fattura_xml("01111111111", "Pesce Fresco Srl", "BA000123", "2026-10-01", "122.00",
                                modalita="MP12", scadenza="2026-11-30")),
        ("2", ieri, fattura_xml("02222222222", "Studio Rossi", "7/2026", "2026-10-02", "500.00")),
    ])
    a, k = _importa(client, z)
    assert a["n_nuove"] == 2 and k["n_nuove"] == 2 and a["ricezione_a"] == ieri.isoformat()
    d = client.get("/tesoreria/fatture", params={"q": "pesce"}).json()["fatture"][0]
    det = client.get(f"/tesoreria/fatture/{d['id']}", params={"xml": True}).json()
    assert det["iva"][0]["aliquota"] == 22.0 and det["scadenze_file"][0]["modalita"] == "MP12"
    assert det["rate"][0]["data_scadenza"] == "2026-11-30" and not det["rate"][0]["data_stimata"]
    assert "Pesce Fresco" in det["xml"]

    # stesso ZIP: riconosciuto e rifiutato alla conferma
    a2 = client.post("/tesoreria/fatture/anteprima", files={"file": ("bis.zip", z, "application/zip")}).json()
    assert a2["gia_importato"] and a2["n_nuove"] == 0 and a2["n_gia_presenti"] == 2
    assert client.post("/tesoreria/fatture/conferma", json={"token": a2["token"]}).status_code == 409

    # ZIP diverso: una già presente per idfile, una con stessa P.IVA + numero + data ma idfile diverso
    z3 = zip_fatture([
        ("1", ieri, fattura_xml("01111111111", "Pesce Fresco Srl", "BA000123", "2026-10-01", "122.00")),
        ("9", ieri, fattura_xml("02222222222", "Studio Rossi", "7/2026", "2026-10-02", "500.00")),
        ("3", ieri, fattura_xml("03333333333", "Carni Spa", "55", "2026-10-03", "61.00")),
    ])
    a3, k3 = _importa(client, z3)
    assert a3["n_nuove"] == 1 and a3["n_gia_presenti"] == 1 and a3["n_doppie_documento"] == 1
    storico = client.get("/tesoreria/fatture/import").json()
    assert [i["n_collegate"] for i in storico] == [1, 2]

    # eliminazione: spariscono solo le fatture inserite per prime da quell'import
    assert client.delete(f"/tesoreria/fatture/import/{storico[0]['id']}").status_code == 400
    assert client.delete(f"/tesoreria/fatture/import/{storico[0]['id']}?conferma=true").json()["fatture_eliminate"] == 1
    assert sorted(_stati(client)) == ["7/2026", "BA000123"]


def test_import_errori(client):
    r = client.post("/tesoreria/fatture/anteprima", files={"file": ("x.zip", b"non zip", "application/zip")})
    assert r.status_code == 400 and "ZIP" in r.json()["detail"]
    utente_corrente["u"] = VIEWER
    z = zip_fatture([("1", OGGI, fattura_xml("01111111111", "A", "1", "2026-10-01", "10.00"))])
    assert client.post("/tesoreria/fatture/anteprima", files={"file": ("x.zip", z, "application/zip")}).status_code == 403
    assert client.get("/tesoreria/fatture").status_code == 200


# ── Stato ──────────────────────────────────────────────────────────────────────

def test_stato_rispetto_a_passcom_e_banca(client, Sessione):
    reg = OGGI - timedelta(days=4)                    # ultima registrazione dello studio → limite = reg − 15
    limite = reg - timedelta(days=15)
    _passcom(Sessione, reg, [
        ("601.00001", "PESCE FRESCO S.R.L.", "123", date(2026, 10, 1), "122.00", date(2026, 11, 30)),
        # stesso numero e data ma altro fornitore: non deve abbinarsi alla fattura di Carni
        ("601.00009", "ALTRO FORNITORE SNC", "55", date(2026, 10, 3), "61.00", date(2026, 11, 3)),
    ])
    _uscita(Sessione, limite - timedelta(days=5), "-250.00", "LUCE E GAS SPA", abi="31//22")
    _importa(client, zip_fatture([
        ("1", limite - timedelta(days=10), fattura_xml("01111111111", "Pesce Fresco Srl", "BA000123", "2026-10-01", "122.00")),
        ("2", limite + timedelta(days=2), fattura_xml("03333333333", "Carni Spa", "55", "2026-10-03", "61.00",
                                                      modalita="MP05", scadenza=(OGGI + timedelta(days=20)).isoformat())),
        ("3", limite - timedelta(days=10), fattura_xml("04444444444", "Ferramenta Bianchi", "88", "2026-09-01", "45.00")),
        ("4", limite - timedelta(days=90), fattura_xml("05555555555", "Vecchio Fornitore", "12", "2026-06-01", "30.00")),
        ("5", limite - timedelta(days=8), fattura_xml("06666666666", "Luce e Gas Spa", "E-900", "2026-09-10", "250.00",
                                                      modalita="MP19", scadenza=(limite - timedelta(days=4)).isoformat())),
        ("6", limite + timedelta(days=1), fattura_xml("IE999", "Pubblicita Ltd", "10/1", "2026-10-05", "12.20",
                                                      tipo="TD17", paese="IE")),
        ("7", limite + timedelta(days=3), fattura_xml("03333333333", "Carni Spa", "NC1", "2026-10-06", "11.00", tipo="TD04")),
    ]))
    stati = _stati(client)
    assert stati == {"BA000123": "in_scadenzario", "55": "da_registrare", "88": "chiusa", "12": "chiusa",
                     "E-900": "pagata_banca", "10/1": "autofattura", "NC1": "da_registrare"}
    with Sessione() as db:
        assert db.query(TesoreriaFornitorePiva).one().codice_fornitore == "601.00001"   # imparato da Passcom
        st = stato_fatture(db)
    # debiti per la previsione: Carni 61 − nota di credito 11 = 50, alla scadenza del file
    assert [(r.fornitore, importo, r.data_scadenza) for r, importo in st["debiti"]] == \
        [("Carni Spa", Decimal("50.00"), OGGI + timedelta(days=20))]

    r = client.get("/tesoreria/fatture", params={"stato": "da_registrare,chiusa"}).json()
    assert r["limite_da_registrare"] == limite.isoformat() and r["totale"] == 4
    assert r["conteggi"]["da_registrare"]["n"] == 2

    # una fattura chiusa ma recente (cercata in banca) segnata pagata a mano con l'endpoint dello scadenzario
    ferr = client.get("/tesoreria/fatture", params={"q": "ferramenta"}).json()["fatture"][0]
    assert ferr["rate"][0]["data_stimata"]
    k = client.post("/tesoreria/scadenzario/pagate-manuali", json={"chiavi": [ferr["rate"][0]["chiave"]]})
    assert k.status_code == 200 and k.json()["segnate"] == 1
    assert _stati(client)["88"] == "pagata_manuale"

    e = client.get("/tesoreria/fatture/da-registrare/export", params={"formato": "csv"})
    assert e.status_code == 200 and "Carni Spa" in e.content.decode("utf-8-sig", "replace")


def test_fattura_da_registrare_entra_in_previsione(client, Sessione):
    reg = OGGI - timedelta(days=1)
    _passcom(Sessione, reg, [("601.00001", "ALTRO", "1", date(2026, 1, 1), "10.00", OGGI + timedelta(days=200))])
    scad = OGGI + timedelta(days=40)
    _importa(client, zip_fatture([("1", OGGI, fattura_xml("03333333333", "Carni Spa", "77", OGGI.isoformat(), "305.00",
                                                          modalita="MP12", scadenza=scad.isoformat()))]))
    p = client.get("/tesoreria/previsione")
    assert p.status_code == 200, p.text
    righe = p.json()["scenari"]["realista"]
    mese = next(r for r in righe if (r["anno"], r["mese"]) == (scad.year, scad.month))
    assert mese["uscite_certe"]["fatture"] == 305.0


# ── Calcoli puri ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("numero,atteso", [
    ("BA046401", "46401"), ("991/2026", "912026"), ("351697231", "697231"), ("4127/PV", "4127"),
    ("INR1379163", "379163"), ("it-I-01192347", "192347"), ("NC", ""),
])
def test_numero_passcom(numero, atteso):
    assert numero_passcom(numero) == atteso


def _f(**k):
    base = dict(impronta="SDI:1", nota_credito=False, numero="1", data_documento=date(2026, 10, 1),
                cedente_denominazione="X", totale=Decimal("1220.00"), ritenuta=None, rate=[])
    base.update(k)
    return SimpleNamespace(**base)


def _r(numero, modalita, scad, importo):
    return SimpleNamespace(numero=numero, modalita=modalita, data_scadenza=scad, importo=importo)


def test_rate_da_pagare():
    # parcella con ritenuta e senza rate: totale − ritenuta, data stimata dai giorni abituali
    r = rate_da_pagare(_f(ritenuta=Decimal("200.00")), "C", 45)
    assert [(x.importo, x.data_scadenza, x.data_stimata, x.tipo_pagamento) for x in r] == \
        [(Decimal("1020.00"), date(2026, 11, 15), True, "NON INDICATA")]
    # due rate con importo: si usano quelle, con la modalità del file
    r = rate_da_pagare(_f(rate=[_r(1, "MP12", date(2026, 11, 30), Decimal("610.00")),
                                _r(2, "MP12", date(2026, 12, 31), Decimal("610.00"))]), "C", None)
    assert [(x.chiave, x.tipo_pagamento, x.importo) for x in r] == \
        [("XML:SDI:1#1", "RIC.BANC.", Decimal("610.00")), ("XML:SDI:1#2", "RIC.BANC.", Decimal("610.00"))]
    # rata senza importo: totale, con la data del file; nota di credito negativa
    r = rate_da_pagare(_f(nota_credito=True, totale=Decimal("50.00"), rate=[_r(1, "MP05", date(2026, 10, 20), None)]), "C", None)
    assert [(x.importo, x.data_scadenza, x.data_stimata) for x in r] == [(Decimal("-50.00"), date(2026, 10, 20), False)]


def test_compensa_note_e_giorni_abituali():
    def rata(forn, scad, imp):
        return RataXml(chiave=f"{forn}{scad}", impronta="x", numero_rata=1, data_scadenza=scad, data_stimata=False,
                       tipo_pagamento="BONIFICO", codice_fornitore=forn, fornitore=forn, importo=Decimal(imp),
                       numero_documento=None, data_documento=None)
    rate = [rata("A", date(2026, 11, 1), "100"), rata("A", date(2026, 12, 1), "100"), rata("A", date(2026, 11, 5), "-150"),
            rata("B", date(2026, 11, 2), "40"), rata("C", date(2026, 11, 3), "-10")]
    assert [(r.codice_fornitore, imp) for r, imp in compensa_note(rate)] == [("B", Decimal("40")), ("A", Decimal("50"))]
    g = giorni_abituali([("P", date(2026, 1, 1), date(2026, 1, 31)), ("P", date(2026, 2, 1), date(2026, 3, 3)),
                         ("P", date(2026, 3, 1), date(2026, 5, 30)), ("Q", date(2026, 1, 1), None)])
    assert g == {"P": 30}


def test_iva_mensile_da_vendite_e_fatture(client, Sessione, monkeypatch):
    import app.routers.tesoreria_iva as modulo_iva
    anno = OGGI.year - 1                                   # anno concluso: tutti i mesi completi
    monkeypatch.setattr(modulo_iva, "_mesi_in_stagione", lambda db, a: {7, 8})
    monkeypatch.setattr(modulo_iva, "vendite_iva_per_mese", lambda db, a: (
        {(a, 7): Decimal("100.00"), (a, 8): Decimal("900.00")}, {(a, 7): Decimal("1100"), (a, 8): Decimal("9900")}))
    _importa(client, zip_fatture([
        ("1", date(anno, 7, 10), fattura_xml("01111111111", "Pesce Fresco Srl", "1", f"{anno}-07-10", "610.00")),
        ("2", date(anno, 8, 10), fattura_xml("01111111111", "Pesce Fresco Srl", "2", f"{anno}-08-10", "122.00")),
        ("3", date(anno, 8, 11), fattura_xml("IE1", "Ads Ltd", "3", f"{anno}-08-11", "1220.00", tipo="TD17", paese="IE")),
        ("4", date(anno, 12, 30), fattura_xml("01111111111", "Pesce Fresco Srl", "4", f"{anno}-12-30", "12.20")),
        ("5", OGGI, fattura_xml("01111111111", "Pesce Fresco Srl", "5", OGGI.isoformat(), "12.20")),
    ]))
    r = client.get("/tesoreria/iva", params={"anno": anno}).json()
    mesi = {m["mese"]: m for m in r["mesi"]}
    assert mesi[7]["acquisti"] == 110.0 and mesi[7]["saldo"] == -10.0 and mesi[7]["versamento"] == 0
    # agosto: 900 − 22 (autofattura esclusa) − 10 di credito = 868 da versare il 16/9
    assert mesi[8]["acquisti"] == 22.0 and mesi[8]["versamento"] == 868.0 and mesi[8]["scadenza"] == f"{anno}-09-16"
    assert r["credito_fine_anno"] == 2.2 and all(m["completo"] for m in r["mesi"])


def test_fattura_sdi_collegata_a_spesa_straordinaria_poi_registrata(client, Sessione, test_engine):
    from sqlalchemy import text
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_interventi, tesoreria_impegni RESTART IDENTITY CASCADE"))
    reg = OGGI - timedelta(days=1)
    _passcom(Sessione, reg, [("601.00001", "ALTRO", "1", date(2026, 1, 1), "10.00", OGGI + timedelta(days=200))])
    scad = OGGI + timedelta(days=40)
    _importa(client, zip_fatture([("1", OGGI, fattura_xml("03333333333", "Piscine Spa", "77", OGGI.isoformat(), "3050.00",
                                                          modalita="MP05", scadenza=scad.isoformat()))]))
    i = client.post("/tesoreria/piani/interventi", json={"descrizione": "Piscina", "fornitore": "Piscine Spa", "importo_stimato": "10000"}).json()
    f = client.get(f"/tesoreria/piani/interventi/{i['id']}/fatture").json()
    sdi = next(c for c in f["candidate"] if c["origine"] == "sdi")
    assert sdi["suggerita"] is True and sdi["importo"] == 3050
    r = client.post(f"/tesoreria/piani/interventi/{i['id']}/fatture", json={"chiave": sdi["chiave"]})
    assert r.status_code == 200, r.text
    assert r.json()["residuo"] == 6950
    mese = next(x for x in client.get("/tesoreria/previsione").json()["scenari"]["realista"] if (x["anno"], x["mese"]) == (scad.year, scad.month))
    assert mese["uscite_certe"].get("interventi") == 3050 and "fatture" not in mese["uscite_certe"]
    # lo studio la registra: il collegamento passa alla scadenza Passcom
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_scadenze, tesoreria_scad_import RESTART IDENTITY CASCADE"))
    _passcom(Sessione, OGGI, [("601.00002", "PISCINE SPA", "77", OGGI, "3050.00", scad)])
    client.post("/tesoreria/impegni/genera")
    collegate = client.get(f"/tesoreria/piani/interventi/{i['id']}/fatture").json()["collegate"]
    assert [(c["origine"], c["importo"]) for c in collegate] == [("passcom", 3050)]


def test_fattura_chiusa_assegnata_a_spesa_esce_dallo_storico(client, Sessione, test_engine):
    """Fattura vecchia e chiusa assegnata dalla scheda Fatture: modalità e data proposte dalla fattura, modificabili;
    l'importo esce dallo storico delle uscite (Ri.Ba.) del mese di pagamento, mai oltre quanto uscito."""
    from app.models.tesoreria import TesoreriaCategoria
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_interventi, tesoreria_impegni, tesoreria_categorie RESTART IDENTITY CASCADE"))
    reg = OGGI - timedelta(days=1)
    _passcom(Sessione, reg, [("601.00001", "ALTRO", "1", date(2026, 1, 1), "10.00", OGGI + timedelta(days=200))])
    ricevuta = OGGI - timedelta(days=300)
    scad = ricevuta + timedelta(days=30)
    _importa(client, zip_fatture([
        ("1", ricevuta, fattura_xml("03333333333", "Arredi Spa", "77", ricevuta.isoformat(), "305.00",
                                    modalita="MP12", scadenza=scad.isoformat())),
        ("2", ricevuta, fattura_xml("03333333333", "Arredi Spa", "78", ricevuta.isoformat(), "50.00", tipo="TD20")),
    ]))
    with Sessione() as db:
        cat = TesoreriaCategoria(codice="fornitori_riba", nome="Fornitori Ri.Ba.", tipo="uscita")
        db.add(cat)
        db.commit()
        cat_id = cat.id
    _uscita(Sessione, scad, "-1000.00", "RIBA CUMULATIVA", abi="31//48")
    with Sessione() as db:
        db.query(TesoreriaMovimento).update({TesoreriaMovimento.categoria_id: cat_id})
        db.commit()
    elenco = client.get("/tesoreria/fatture", params={"per_pagina": 500}).json()["fatture"]
    ids = {f["numero"]: f["id"] for f in elenco}
    assert {f["numero"]: f["stato"] for f in elenco}["77"] == "chiusa"
    i = client.post("/tesoreria/piani/interventi", json={"descrizione": "Sala da pranzo", "anno": 2026}).json()
    assert i["anno"] == 2026
    r = client.post(f"/tesoreria/piani/interventi/{i['id']}/fatture-sdi", json={"fattura_ids": [ids["77"], ids["78"]]})
    assert r.status_code == 200, r.text
    assert r.json()["n_nuove"] == 1 and len(r.json()["saltate"]) == 1      # l'autofattura TD20 non si assegna
    assert r.json()["spesa"]["costo_finale"] == 305
    f = client.get(f"/tesoreria/piani/interventi/{i['id']}/fatture").json()["collegate"][0]
    assert f["modalita_pagamento"] == "riba" and f["data_pagamento"] == scad.isoformat()
    # la scheda Fatture mostra la spesa e filtra
    assegnate = client.get("/tesoreria/fatture", params={"spesa": "si"}).json()["fatture"]
    assert [x["numero"] for x in assegnate] == ["77"] and assegnate[0]["spesa"]["descrizione"] == "Sala da pranzo"
    p = client.get("/tesoreria/previsione").json()
    assert p["straordinarie_tolte"] == [{"categoria": "fornitori_riba", "categoria_nome": "Fornitori Ri.Ba.",
                                         "anno": scad.year, "mese": scad.month, "importo": 305.0}]
    # contanti: niente da togliere
    assert client.put(f"/tesoreria/piani/interventi/fatture/{f['id']}", json={"modalita_pagamento": "contanti"}).status_code == 200
    assert client.get("/tesoreria/previsione").json()["straordinarie_tolte"] == []
    assert client.put(f"/tesoreria/piani/interventi/fatture/{f['id']}", json={"modalita_pagamento": "xx"}).status_code == 400
    # anno scritto a metà nel campo data (0025): rifiutato
    assert client.put(f"/tesoreria/piani/interventi/fatture/{f['id']}", json={"data_pagamento": "0025-01-01"}).status_code == 400
    # riassegnata a un'altra spesa: si sposta con la sua modalità
    j = client.post("/tesoreria/piani/interventi", json={"descrizione": "Altro lavoro"}).json()
    r = client.post(f"/tesoreria/piani/interventi/{j['id']}/fatture-sdi", json={"fattura_ids": [ids["77"]]})
    assert r.json()["n_spostate"] == 1
    assert client.get(f"/tesoreria/piani/interventi/{j['id']}/fatture").json()["collegate"][0]["modalita_pagamento"] == "contanti"


def test_acquisto_estero_td18_assegnato_a_spesa_per_imponibile(client, Sessione, test_engine):
    """Integrazione TD18 (acquisto dall'estero, unica traccia nello SDI): si assegna per l'imponibile alla data della
    fattura originale, senza modalità né data di pagamento (le inserisce l'utente); la spesa risulta pagata."""
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_interventi, tesoreria_impegni RESTART IDENTITY CASCADE"))
    _passcom(Sessione, OGGI - timedelta(days=1), [("601.00001", "ALTRO", "1", date(2026, 1, 1), "10.00", OGGI + timedelta(days=200))])
    ricevuta = OGGI - timedelta(days=40)
    originale = ricevuta - timedelta(days=5)
    _importa(client, zip_fatture([("1", ricevuta, fattura_xml("ESB1", "Arredi Esteri SL", "10/134", ricevuta.isoformat(),
                                                              "122.00", tipo="TD18", paese="ES",
                                                              collegata=("11643", originale.isoformat())))]))
    f = client.get("/tesoreria/fatture").json()["fatture"][0]
    assert f["stato"] == "autofattura" and f["assegnabile"] is True
    i = client.post("/tesoreria/piani/interventi", json={"descrizione": "Arredi terrazza", "importo_stimato": "100"}).json()
    r = client.post(f"/tesoreria/piani/interventi/{i['id']}/fatture-sdi", json={"fattura_ids": [f["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["n_nuove"] == 1 and r.json()["saltate"] == []
    assert r.json()["spesa"]["costo_finale"] == 100 and r.json()["spesa"]["stato"] == "pagato"
    c = client.get(f"/tesoreria/piani/interventi/{i['id']}/fatture").json()["collegate"]
    assert [(x["importo"], x["data_scadenza"], x["numero_documento"], x["modalita_pagamento"], x["data_pagamento"],
             x["fattura_id"]) for x in c] == [(100, originale.isoformat(), "10/134", None, None, f["id"])]
    assert client.get("/tesoreria/fatture", params={"spesa": "si"}).json()["fatture"][0]["spesa"]["descrizione"] == "Arredi terrazza"
    # di nuovo sulla stessa spesa: già collegata; su un'altra: spostata
    r = client.post(f"/tesoreria/piani/interventi/{i['id']}/fatture-sdi", json={"fattura_ids": [f["id"]]})
    assert r.json()["n_gia"] == 1
    j = client.post("/tesoreria/piani/interventi", json={"descrizione": "Altro"}).json()
    assert client.post(f"/tesoreria/piani/interventi/{j['id']}/fatture-sdi", json={"fattura_ids": [f["id"]]}).json()["n_spostate"] == 1


def test_fattura_leggibile_e_pdf_del_fornitore(client):
    """Righe della fattura dall'XML salvato; allegati letti dallo ZIP originale: PDF nel browser, il resto scaricato."""
    import base64
    pdf = b"%PDF-1.4 finto"
    xml = fattura_xml("03333333333", "Arredi Spa", "77", OGGI.isoformat(), "122.00", modalita="MP05",
                      scadenza=OGGI.isoformat()).decode()
    xml = xml.replace("<DatiBeniServizi>", "<DatiBeniServizi><DettaglioLinee><NumeroLinea>1</NumeroLinea>"
                      "<Descrizione>TAVOLO ROVERE 80x80</Descrizione><Quantita>2.00</Quantita><UnitaMisura>PZ</UnitaMisura>"
                      "<PrezzoUnitario>50.00</PrezzoUnitario><PrezzoTotale>100.00</PrezzoTotale><AliquotaIVA>22.00</AliquotaIVA>"
                      "</DettaglioLinee>")
    xml = xml.replace("</FatturaElettronicaBody>",
                      f"<Allegati><NomeAttachment>fattura.pdf</NomeAttachment><FormatoAttachment>PDF</FormatoAttachment>"
                      f"<Attachment>{base64.b64encode(pdf).decode()}</Attachment></Allegati>"
                      f"<Allegati><NomeAttachment>nota.html</NomeAttachment><FormatoAttachment>HTML</FormatoAttachment>"
                      f"<Attachment>{base64.b64encode(b'<script>x</script>').decode()}</Attachment></Allegati>"
                      "</FatturaElettronicaBody>")
    _importa(client, zip_fatture([("1", OGGI, xml.encode())]))
    fid = client.get("/tesoreria/fatture").json()["fatture"][0]["id"]
    d = client.get(f"/tesoreria/fatture/{fid}/documento")
    assert d.status_code == 200, d.text
    d = d.json()
    assert d["tipo_nome"] == "Fattura" and d["cedente"]["denominazione"] == "Arredi Spa"
    assert d["righe"] == [{"numero": "1", "codice": None, "descrizione": "TAVOLO ROVERE 80x80", "quantita": 2.0, "unita": "PZ",
                           "prezzo_unitario": 50.0, "sconti": None, "prezzo_totale": 100.0, "aliquota": 22.0, "natura": None}]
    assert d["pagamenti"][0]["modalita"] == "Bonifico"
    assert [(a["nome"], a["formato"]) for a in d["allegati"]] == [("fattura.pdf", "pdf"), ("nota.html", "html")]
    r = client.get(f"/tesoreria/fatture/{fid}/allegati/0")
    assert r.status_code == 200 and r.content == pdf and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    r = client.get(f"/tesoreria/fatture/{fid}/allegati/1")
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["content-disposition"].startswith("attachment")
    assert client.get(f"/tesoreria/fatture/{fid}/allegati/5").status_code == 404


def test_fattura_vecchia_pagata_da_bonifico_gia_straordinario_non_tolta_due_volte(client, Sessione, test_engine):
    """Fattura chiusa, non abbinata, pagata da un bonifico di pari importo già segnato straordinario: niente da togliere
    e data vera del bonifico proposta al collegamento."""
    from app.models.tesoreria import TesoreriaCategoria
    with test_engine.begin() as conn:
        conn.execute(text("TRUNCATE tesoreria_interventi, tesoreria_impegni, tesoreria_categorie RESTART IDENTITY CASCADE"))
    _passcom(Sessione, OGGI - timedelta(days=1), [("601.00001", "ALTRO", "1", date(2026, 1, 1), "10.00", OGGI + timedelta(days=200))])
    ricevuta = OGGI - timedelta(days=300)
    scad = ricevuta + timedelta(days=30)
    _importa(client, zip_fatture([("1", ricevuta, fattura_xml("03333333333", "B &amp; T S.r.l.", "77", ricevuta.isoformat(),
                                                              "5544.90", modalita="MP05", scadenza=scad.isoformat()))]))
    with Sessione() as db:
        cat = TesoreriaCategoria(codice="fornitori_bonifici", nome="Fornitori – bonifici", tipo="uscita")
        db.add(cat)
        db.commit()
        cat_id = cat.id
    pagato = scad - timedelta(days=1)
    _uscita(Sessione, pagato, "-5544.90", "B&T srl Dorelan")
    _uscita(Sessione, pagato, "-1000.00", "ALTRO FORNITORE")
    with Sessione() as db:
        db.query(TesoreriaMovimento).update({TesoreriaMovimento.categoria_id: cat_id})
        db.query(TesoreriaMovimento).filter(TesoreriaMovimento.importo == Decimal("-5544.90")).update({TesoreriaMovimento.straordinario: True})
        db.commit()
    fid = client.get("/tesoreria/fatture").json()["fatture"][0]["id"]
    i = client.post("/tesoreria/piani/interventi", json={"descrizione": "Progetto 4 stelle", "anno": 2025}).json()
    assert client.post(f"/tesoreria/piani/interventi/{i['id']}/fatture-sdi", json={"fattura_ids": [fid]}).status_code == 200
    f = client.get(f"/tesoreria/piani/interventi/{i['id']}/fatture").json()["collegate"][0]
    assert f["data_pagamento"] == pagato.isoformat() and f["pagamento_banca"] == {"data": pagato.isoformat(), "straordinario": True}
    p = client.get("/tesoreria/previsione").json()
    assert p["straordinarie_tolte"] == [] and not any("Spese straordinarie" in a for a in p["avvisi"])
    # linea "senza le spese straordinarie" sul passato: il bonifico straordinario conta una volta sola
    from app.routers.tesoreria_previsione import _straordinarie_pagate, dati_previsione
    with Sessione() as db:
        pagate = _straordinarie_pagate(db, dati_previsione(db, OGGI), date(2000, 1, 1))
    assert pagate == {(pagato.year, pagato.month): Decimal("5544.90")}


def test_importo_dovuto_solo_se_la_fattura_chiede_meno_di_passcom():
    def f(rate, **k):
        k.setdefault("autofattura", False)
        return _f(rate=[_r(i + 1, "MP19", None, v) for i, v in enumerate(rate)], **k)
    sc = [SimpleNamespace(importo=Decimal("724.68"))]
    assert importo_dovuto(f([Decimal("120.56")]), sc) == Decimal("120.56")       # caso Sky
    assert importo_dovuto(f([Decimal("0.00")]), sc) == Decimal("0.00")           # tutto scalato dal fornitore
    assert importo_dovuto(f([Decimal("724.68")]), sc) is None                     # uguale
    assert importo_dovuto(f([Decimal("724.67")]), sc) is None                     # entro il centesimo
    assert importo_dovuto(f([Decimal("800.00")]), sc) is None                     # mai alzare Passcom
    # senza rate (o con una rata senza importo): totale − ritenuta, come in rate_da_pagare()
    assert importo_dovuto(f([Decimal("100.00"), None]), sc) is None               # totale 1.220 > Passcom
    assert importo_dovuto(f([], totale=Decimal("0.00")), sc) == Decimal("0.00")   # caso CHS: saldo d'ordine già pagato
    assert importo_dovuto(f([], totale=Decimal("724.68"), ritenuta=Decimal("100.00")), sc) == Decimal("624.68")
    # omaggio senza rivalsa IVA (caso CHS 155/OMA): la rata c'è, ma non è dovuto nulla
    omaggio = ("FATTURA IMMEDIATA OMAGGIO\nCESSIONE GRATUITA A TITOLO DI OMAGGIO AI SENSI DELL'ART. 2 DPR 633/72, "
               "SENZA OBBLIGO DI RIVALSA IVA ART. 18 DPR 633/72\nNULLA E' DOVUTO AL CEDENTE")
    assert importo_dovuto(f([Decimal("54.11")], causale=omaggio), [SimpleNamespace(importo=Decimal("54.11"))]) == 0
    assert rate_da_pagare(f([Decimal("54.11")], causale=omaggio), "C", None) == []
    assert importo_dovuto(f([Decimal("54.11")], causale="OMAGGIO CON RIVALSA IVA"),
                          [SimpleNamespace(importo=Decimal("54.11"))]) is None
    assert importo_dovuto(f([Decimal("54.11")], causale="Non si assumono responsabilità... importo dovuto"),
                          [SimpleNamespace(importo=Decimal("54.11"))]) is None
    assert importo_dovuto(f([Decimal("120.56")]), sc * 2) is None                 # più scadenze Passcom
    assert importo_dovuto(f([Decimal("120.56")], nota_credito=True), sc) is None
    assert importo_dovuto(f([Decimal("120.56")], autofattura=True), sc) is None


def test_scadenzario_usa_importo_della_fattura_elettronica(client, Sessione, test_engine):
    """Fattura con totale 724,68 e rata da 120,56; Passcom registra 724,68 e un pareggio da 120,56 (il pagamento
    in banca): la scadenza è chiusa, i 604,12 restanti sono non dovuti e vanno nell'export per lo studio."""
    reg = OGGI - timedelta(days=1)
    doc = date(2026, 4, 1)
    _passcom(Sessione, reg, [
        ("601.00359", "TV SATELLITE S.R.L.", "697231", doc, "724.68", date(2026, 4, 1)),
        ("601.00360", "ALTRO SNC", "11", doc, "50.00", date(2026, 4, 1)),
    ])
    with Sessione() as db:
        imp = db.query(TesoreriaScadImport).one()
        db.add(TesoreriaScadenza(import_id=imp.id, chiave="601.00359||2026-04-28|-120.56", data_scadenza=date(2026, 4, 28),
                                 tipo_pagamento="*PAREGGIO*", pareggio=True, data_documento=date(2026, 4, 28),
                                 codice_fornitore="601.00359", fornitore="TV SATELLITE S.R.L.", importo=Decimal("-120.56")))
        db.commit()
    _importa(client, zip_fatture([
        ("1", doc, fattura_xml("07777777777", "Tv Satellite Srl", "351697231", doc.isoformat(), "724.68",
                               modalita="MP19", scadenza="2026-04-28", rata="120.56")),
        ("2", doc, fattura_xml("08888888888", "Altro Snc", "11", doc.isoformat(), "50.00", modalita="MP05", rata="50.00")),
    ]))
    st = client.get("/tesoreria/scadenzario/stato").json()
    righe = {r["numero_documento"]: r for r in st["scadenze"] if not r["pareggio"]}
    sky = righe["697231"]
    assert (sky["stato"], sky["importo"], sky["importo_passcom"], sky["non_dovuto"], sky["aperto"], sky["fattura_xml"]) \
        == ("compensata", 120.56, 724.68, 604.12, 0, "351697231")
    assert righe["11"]["non_dovuto"] == 0 and righe["11"]["stato"] == "scaduta"   # importo uguale: non toccata
    assert st["totali"]["non_dovuto"] == {"n": 1, "importo": 604.12}
    assert st["totali"]["scaduto"]["importo"] == 50
    e = client.get("/tesoreria/scadenzario/da-segnalare/export", params={"formato": "csv"}).content.decode("utf-8-sig")
    assert "TV SATELLITE" in e and "Non dovuto: in Passcom 724,68 €" in e and "chiede 120,56 €" in e


def test_estratto_conto_fornitore(client, Sessione):
    """Fatture SDI + pagamenti in banca per nome e IBAN, codice conto da Passcom, nota manuale, nome in banca imparato,
    export. Dati sintetici."""
    reg = OGGI - timedelta(days=1)
    _passcom(Sessione, reg, [("601.00001", "PESCE FRESCO S.R.L.", "2", date(2026, 3, 1), "200.00", date(2026, 4, 30))])
    _importa(client, zip_fatture([
        ("1", date(2025, 11, 2), fattura_xml("01111111111", "Pesce Fresco Srl", "1", "2025-11-02", "122.00")),
        ("2", date(2026, 3, 1), fattura_xml("01111111111", "Pesce Fresco Srl", "2", "2026-03-01", "200.00")),
        ("3", date(2026, 3, 5), fattura_xml("01111111111", "Pesce Fresco Srl", "NC3", "2026-03-05", "20.00", tipo="TD04")),
        ("4", date(2026, 2, 1), fattura_xml("02222222222", "A2A Energia SpA", "E1", "2026-02-01", "80.00")),
    ]))
    _uscita(Sessione, date(2025, 11, 20), "-122.00", "PESCE FRESCO SRL")
    _uscita(Sessione, date(2026, 2, 20), "-80.00", "A2A SPA", abi="31//22")
    el = client.get("/tesoreria/fornitori").json()
    pesce = next(f for f in el["fornitori"] if f["piva"] == "01111111111")
    # Dare/Avere dall'apertura (01/01/2026): la fattura 2025 pagata nel 2025 resta da consultare
    assert (pesce["codice_conto"], pesce["avere"], pesce["dare"], pesce["saldo"]) == ("601.00001", 200.0, 20.0, 180.0)

    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2025,2026"}).json()
    a25, a26 = e["anni"]
    assert (a25["saldo_iniziale"], a25["saldo_finale"], a26["saldo_iniziale"], a26["saldo_finale"]) == (0, 0, 0, 180)
    assert [(r["tipo"], r["dare"], r["avere"], r["saldo"]) for r in a26["righe"]] == \
        [("fattura", 0, 200, 200), ("nota_credito", 20, 0, 180)]
    assert e["passcom"] == {"aperto": 200.0, "n_scadenze": 1} and e["note_generali"]       # 180 ≠ 200

    chiave = a26["righe"][0]["chiave"]
    assert client.put("/tesoreria/fornitori/note", json={"chiave": chiave, "piva": "01111111111",
                                                        "nota": "chiedere la nota"}).status_code == 200
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2026"}).json()
    assert e["anni"][0]["righe"][0]["nota_manuale"] == "chiedere la nota"

    # modalità Check: fattura 200 e nota di credito 20 non si pareggiano → restano da mettere a posto (180 = saldo)
    assert e["check"] == {"n_da_sistemare": 2, "da_sistemare": 180.0, "n_barrate": 0}
    nc = e["anni"][0]["righe"][1]
    assert nc["check"]["barrata"] is False
    assert client.put("/tesoreria/fornitori/01111111111/check", json={"chiave": nc["chiave"], "barrata": True}).status_code == 200
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2026"}).json()
    assert e["anni"][0]["righe"][1]["check"] == {"barrata": True, "gruppo": None, "regola": "barrata a mano", "manuale": True}
    assert e["check"] == {"n_da_sistemare": 1, "da_sistemare": 200.0, "n_barrate": 1}
    assert client.put("/tesoreria/fornitori/01111111111/check", json={"chiave": nc["chiave"], "barrata": "si"}).status_code == 400
    assert client.put("/tesoreria/fornitori/01111111111/check", json={"chiave": nc["chiave"], "barrata": None}).status_code == 200
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2026"}).json()
    assert e["check"]["n_barrate"] == 0

    # A2A: 'A2A SPA' non basta per il nome (parola corta) → possibile, poi imparato con un clic
    a2a = client.get("/tesoreria/fornitori/02222222222/estratto").json()
    assert a2a["saldo"] == 80 and a2a["possibili"][0]["nome_banca"] == "A2A" and a2a["possibili"][0]["n"] == 1
    assert client.post("/tesoreria/fornitori/02222222222/nome-banca", json={"nome_banca": "A2A"}).status_code == 200
    a2a = client.get("/tesoreria/fornitori/02222222222/estratto").json()
    assert a2a["saldo"] == 0 and a2a["possibili"] == [] and a2a["codice_conto"] is None
    assert client.put("/tesoreria/fornitori/02222222222/codice-conto", json={"codice": "601.09999"}).status_code == 200
    assert client.get("/tesoreria/fornitori/02222222222/estratto").json()["codice_conto"] == "601.09999"

    # pagamento tolto a mano al fornitore
    mov_id = next(r["movimento_id"] for r in a2a["anni"][0]["righe"] if r["movimento_id"])
    assert client.put(f"/tesoreria/fornitori/movimenti/{mov_id}", json={"piva": None}).status_code == 200
    assert client.get("/tesoreria/fornitori/02222222222/estratto").json()["saldo"] == 80
    assert client.delete(f"/tesoreria/fornitori/movimenti/{mov_id}").status_code == 200
    assert client.get("/tesoreria/fornitori/02222222222/estratto").json()["saldo"] == 0

    # apertura 01/01/2026: tolto il bonifico del 2025, i 122 € non pagati restano prima dell'apertura e non contano
    assert all(r["prima_apertura"] for r in a25["righe"]) and not a26["righe"][0]["prima_apertura"]
    pag25 = next(r["movimento_id"] for r in a25["righe"] if r["tipo"] == "banca")
    assert client.put(f"/tesoreria/fornitori/movimenti/{pag25}", json={"piva": None}).status_code == 200
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2025,2026"}).json()
    assert (e["saldo"], e["anni"][1]["saldo_iniziale"], e["anni"][0]["prima_apertura"]) == (180, 0, True)
    assert e["anni"][0]["righe"][-1]["tipo"] == "chiusura" and not e["anni"][1]["chiusura_possibile"]

    # "considera chiuso l'anno precedente" con l'apertura spostata al 2025: il 2026 riparte da zero
    from app.models.revenue import AppConfig
    with Sessione() as db:
        db.add(AppConfig(key="tesoreria_estratti_apertura", value="2025-01-01"))
        db.commit()
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2026"}).json()
    assert (e["anni"][0]["saldo_iniziale"], e["saldo"], e["anni"][0]["chiusura_precedente"]) == (122, 302, False)
    assert client.put("/tesoreria/fornitori/01111111111/chiusura/2026", json={"chiusa": True}).status_code == 200
    e = client.get("/tesoreria/fornitori/01111111111/estratto", params={"anni": "2025,2026"}).json()
    assert (e["anni"][1]["saldo_iniziale"], e["saldo"], e["anni"][1]["chiusura_precedente"], e["anni_chiusi"]) == \
        (0, 180, True, [2026])
    assert [(r["tipo"], r["dare"]) for r in e["anni"][0]["righe"]][-1] == ("chiusura", 122)
    assert client.put("/tesoreria/fornitori/01111111111/chiusura/2026", json={"chiusa": False}).status_code == 200
    assert client.get("/tesoreria/fornitori/01111111111/estratto").json()["saldo"] == 302
    assert client.put("/tesoreria/fornitori/99999999999/chiusura/2026", json={"chiusa": True}).status_code == 404
    assert client.delete(f"/tesoreria/fornitori/movimenti/{pag25}").status_code == 200
    with Sessione() as db:
        db.query(AppConfig).filter(AppConfig.key == "tesoreria_estratti_apertura").delete()
        db.commit()

    x = client.get("/tesoreria/fornitori/01111111111/estratto/export", params={"anni": "2025,2026", "formato": "csv"})
    testo = x.content.decode("utf-8-sig")
    assert x.status_code == 200 and "Saldo iniziale 2026" in testo and "chiedere la nota" in testo
    assert client.get("/tesoreria/fornitori/99999999999/estratto").status_code == 404
    utente_corrente["u"] = VIEWER
    assert client.put("/tesoreria/fornitori/note", json={"chiave": chiave, "piva": "x", "nota": "y"}).status_code == 403


def test_pagamenti_in_contanti_collegati_alla_cassa(client, Sessione):
    """Uscita di contante già in Cassa proposta per nome e importo, poi collegata; "Pagata in contanti" da Tesoreria
    crea l'uscita in Cassa; la scadenza Passcom risulta pagata a mano, l'estratto ha la riga in Dare; cancellata
    l'uscita in Cassa la scadenza torna aperta. Dati sintetici."""
    from app.models.corrispettivi import CassaMovimento
    reg = OGGI - timedelta(days=1)
    _passcom(Sessione, reg, [("601.00001", "PESCE FRESCO S.R.L.", "7", date(2026, 7, 1), "300.00", date(2026, 7, 31))])
    _importa(client, zip_fatture([
        ("1", date(2026, 7, 1), fattura_xml("01111111111", "Pesce Fresco Srl", "7", "2026-07-01", "300.00")),
        ("2", date(2026, 8, 2), fattura_xml("03333333333", "Frutta Bella Snc", "09", "2026-08-02", "416.00",
                                            modalita="MP01", scadenza="2026-08-02")),
    ]))
    with Sessione() as db:
        db.add(CassaMovimento(tipo="rettifica", data=date(2026, 8, 1), importo=Decimal("-416.00"), note="frutta bella"))
        db.add(CassaMovimento(tipo="rettifica", data=date(2026, 8, 3), importo=Decimal("-50.00"), note="caparra restituita"))
        db.add(CassaMovimento(tipo="versamento", data=date(2026, 8, 4), importo=Decimal("1000.00")))
        db.commit()
    uscite = client.get("/tesoreria/contanti").json()
    assert [(u["importo"], u["proposta"] and u["proposta"]["fornitore"]) for u in uscite] == \
        [(50.0, None), (416.0, "Frutta Bella Snc")]
    frutta = uscite[1]
    assert [d["numero"] for d in frutta["proposta"]["documenti"]] == ["09"]
    r = client.put(f"/tesoreria/contanti/{frutta['cassa_id']}",
                   json={"piva": "03333333333", "chiavi": frutta["proposta"]["chiavi"]})
    assert r.status_code == 200, r.text
    assert client.get("/tesoreria/contanti").json()[1]["collegamento"]["differenza"] == 0
    assert _stati(client)["09"] == "pagata_manuale"
    e = client.get("/tesoreria/fornitori/03333333333/estratto", params={"anni": "2026"}).json()
    assert e["saldo"] == 0 and any(x["tipo"] == "contanti" and x["dare"] == 416 for x in e["anni"][0]["righe"])
    # contanti con scontrino: solo per uscite senza fatture collegate
    assert client.put(f"/tesoreria/contanti/{frutta['cassa_id']}/scontrino", json={"scontrino": True}).status_code == 400
    assert client.put(f"/tesoreria/contanti/{uscite[0]['cassa_id']}/scontrino", json={"scontrino": True}).status_code == 404
    assert client.put(f"/tesoreria/contanti/{uscite[0]['cassa_id']}", json={"piva": "03333333333", "chiavi": []}).status_code == 200
    assert client.get("/tesoreria/fornitori/03333333333/estratto", params={"anni": "2026"}).json()["saldo"] == -50
    assert client.put(f"/tesoreria/contanti/{uscite[0]['cassa_id']}/scontrino", json={"scontrino": True}).status_code == 200
    e = client.get("/tesoreria/fornitori/03333333333/estratto", params={"anni": "2026"}).json()
    assert e["saldo"] == 0 and any(x["tipo"] == "scontrino" and x["avere"] == 50 for x in e["anni"][0]["righe"])
    assert client.put(f"/tesoreria/contanti/{uscite[0]['cassa_id']}", json={"piva": "03333333333", "chiavi": []}).status_code == 200
    assert client.get("/tesoreria/fornitori/03333333333/estratto", params={"anni": "2026"}).json()["saldo"] == 0

    # da Tesoreria: pagata in contanti la scadenza Passcom → uscita creata in Cassa
    doc = client.get("/tesoreria/contanti/documenti", params={"piva": "01111111111", "data": "2026-08-10"}).json()
    assert [(d["origine"], d["numero"], d["importo"]) for d in doc] == [("passcom", "7", 300.0)]
    r = client.post("/tesoreria/contanti", json={"data": "2026-08-10", "importo": "300", "piva": "01111111111",
                                                 "chiavi": [doc[0]["chiave"]]})
    assert r.status_code == 200, r.text
    cassa_id = r.json()["cassa_id"]
    with Sessione() as db:
        mov = db.get(CassaMovimento, cassa_id)
        assert (mov.tipo, mov.importo, mov.note) == ("rettifica", Decimal("-300.00"), "Contanti – Pesce Fresco Srl ft 7")
    riga = next(s for s in client.get("/tesoreria/scadenzario/stato").json()["scadenze"] if s["numero_documento"] == "7")
    assert (riga["stato"], riga["pagata_come"], riga["data_pagamento"]) == ("pagata_manuale", "In contanti (Cassa)", "2026-08-10")
    # la stessa scadenza non si collega a una seconda uscita
    r = client.post("/tesoreria/contanti", json={"data": "2026-08-11", "importo": "300", "piva": "01111111111",
                                                 "chiavi": [doc[0]["chiave"]]})
    assert r.status_code == 409
    # cancellata l'uscita in Cassa, la scadenza torna aperta
    with Sessione() as db:
        db.delete(db.get(CassaMovimento, cassa_id))
        db.commit()
    riga = next(s for s in client.get("/tesoreria/scadenzario/stato").json()["scadenze"] if s["numero_documento"] == "7")
    assert riga["stato"] in ("aperta", "scaduta")
    assert client.post("/tesoreria/contanti", json={"data": "2026-08-10", "importo": "0", "piva": "01111111111"}) \
        .status_code == 400
    utente_corrente["u"] = VIEWER
    assert client.put(f"/tesoreria/contanti/{frutta['cassa_id']}", json={"piva": "x"}).status_code == 403


def test_spese_con_carta_pagano_fatture_e_scadenze(client, Sessione):
    """Estratti delle carte (passo 2): spesa di pari importo → fattura XML e scadenza Passcom `pagata_carta`, righe
    carta nell'estratto del fornitore, integrazione estera per la data della fattura originale, lista da assegnare,
    scelta per spesa e per nome in carta. Dati sintetici."""
    from app.routers.tesoreria_scadenzario_report import stato_scadenze
    _passcom(Sessione, OGGI - timedelta(days=1),
             [("601.00001", "FERRAMENTA ROSSI S.R.L.", "150", date(2026, 3, 1), "150.00", date(2026, 3, 31))])
    _importa(client, zip_fatture([
        ("1", date(2026, 3, 2), fattura_xml("07777777777", "Ferramenta Rossi Srl", "BA000150", "2026-03-01", "150.00")),
        ("2", date(2026, 3, 11), fattura_xml("08888888888", "Market Srl", "M1", "2026-03-10", "45.20")),
        ("3", date(2026, 4, 6), fattura_xml("IE999", "Pubblicita Ltd", "10/1", "2026-04-05", "100.00", tipo="TD17",
                                            paese="IE", collegata=("A1", "2026-03-20"))),
    ]))
    with Sessione() as db:
        conto = TesoreriaConto(codice="AMEX", nome="Carta Test", tipo="carta_credito", formato_estratto="amex")
        db.add(conto)
        db.flush()
        imp = TesoreriaCartaImport(conto_id=conto.id, formato="amex", nome_file="e.pdf", sha256="y" * 64,
                                   periodo_da=date(2026, 2, 1), periodo_a=date(2026, 4, 30))
        db.add(imp)
        db.flush()
        for i, (giorno, descrizione, importo) in enumerate([
                (date(2026, 2, 28), "FERR ROSSI PESARO", "150.00"),       # tondo, nome simile: F1 (Passcom)
                (date(2026, 3, 9), "SUPERMERCATO XYZ 12", "45.20"),       # M1
                (date(2026, 3, 20), "ADV*X1Y2 SERVIZI", "81.97"),         # imponibile della TD17, data originale
                (date(2026, 3, 21), "BAR CENTRALE 7", "3.50"),
                (date(2026, 3, 22), "NEGOZIO ABC", "70.00")]):
            db.add(TesoreriaCartaSpesa(conto_id=conto.id, import_id=imp.id, data_operazione=giorno, descrizione=descrizione,
                                       importo=Decimal(importo), tipo="spesa", impronta=f"S{i}"))
        db.commit()

    stati = _stati(client)
    assert (stati["M1"], stati["BA000150"]) == ("pagata_carta", "in_scadenzario")
    with Sessione() as db:
        f1 = next(r for r in stato_scadenze(db)["scadenze"] if r["numero_documento"] == "150")
    assert (f1["stato"], f1["pagata_come"], f1["data_pagamento"]) == ("pagata_carta", "Carta Test", date(2026, 2, 28))

    market = client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()
    assert market["saldo"] == 0
    carta = [r for r in market["anni"][0]["righe"] if r["tipo"] == "carta"]
    assert [(r["descrizione"], r["dare"], r["collegato_con"]) for r in carta] == [
        ("Pagata con Carta Test – SUPERMERCATO XYZ 12", 45.2, "carta: fattura di pari importo")]
    assert client.get("/tesoreria/fornitori/IE999/estratto").json()["saldo"] == 0

    d = client.get("/tesoreria/carte/da-assegnare").json()
    assert [g["nome_carta"] for g in d["gruppi"]] == ["NEGOZIO ABC", "BAR CENTRALE"]
    assert d["riepilogo"]["importo"]["n"] == 3
    bar, negozio = d["gruppi"][1]["spese"][0], d["gruppi"][0]["spese"][0]
    assert client.put("/tesoreria/carte/nomi", json={"descrizione": bar["descrizione"], "piva": None}).status_code == 200
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/fornitore", json={"piva": "08888888888"}).status_code == 200
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/fornitore", json={"piva": "00000000000"}).status_code == 404
    d = client.get("/tesoreria/carte/da-assegnare").json()
    assert d["gruppi"] == [] and d["riepilogo"]["scontrino"]["n"] == 1 and d["riepilogo"]["manuale"]["n"] == 1
    assert client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()["saldo"] == -70
    assert client.delete(f"/tesoreria/carte/spese/{negozio['id']}/fornitore").status_code == 200
    nomi = client.get("/tesoreria/carte/nomi").json()
    assert [(n["nome_carta"], n["piva"], n["n_spese"]) for n in nomi["nomi"]] == [("BAR CENTRALE", None, 1)]
    # "Non è suo" dall'estratto: torna da assegnare; "Solo queste spese" per più spese insieme
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/fornitore", json={"da_assegnare": True}).status_code == 200
    d = client.get("/tesoreria/carte/da-assegnare").json()
    assert [g["nome_carta"] for g in d["gruppi"]] == ["NEGOZIO ABC"] and {"piva": "08888888888", "nome": "Market Srl"} in d["fornitori"]
    r = client.put("/tesoreria/carte/spese/fornitore", json={"ids": [negozio["id"]], "piva": "08888888888"})
    assert r.status_code == 200 and client.get("/tesoreria/carte/da-assegnare").json()["gruppi"] == []
    assert client.get("/tesoreria/fornitori").json()["n_carte_da_assegnare"] == 0
    righe = client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()["anni"][0]["righe"]
    carta = [r["spesa_id"] for r in righe if r["tipo"] == "carta"]
    assert len(carta) == 2 and negozio["id"] in carta          # SUPERMERCATO (per importo) e NEGOZIO (a mano)

    # scontrino: la spesa resta del fornitore, una riga in Avere la pareggia (saldo a zero, barrate nel Check)
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/scontrino", json={"scontrino": True}).status_code == 200
    e = client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()
    sc = next(r for r in e["anni"][0]["righe"] if r["tipo"] == "scontrino")
    spesa = next(r for r in e["anni"][0]["righe"] if r["spesa_id"] == negozio["id"])
    assert (e["saldo"], sc["avere"], spesa["con_scontrino"]) == (0, 70, True)
    assert sc["check"]["barrata"] and spesa["check"]["regola"] == "collegamento certo"
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/scontrino", json={"scontrino": None}).status_code == 200
    assert client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()["saldo"] == -70
    assert client.put(f"/tesoreria/carte/spese/{negozio['id']}/scontrino", json={"scontrino": "si"}).status_code == 400
    assert client.put(f"/tesoreria/carte/spese/{bar['id']}/scontrino", json={"scontrino": True}).status_code == 400
    # «di solito scontrino» sul nome in carta: anche le spese senza scelta a mano
    assert client.put("/tesoreria/carte/nomi", json={"nome_carta": "NEGOZIO ABC", "piva": "08888888888",
                                                     "scontrino": True}).json()["scontrino"] is True
    assert client.delete(f"/tesoreria/carte/spese/{negozio['id']}/fornitore").status_code == 200
    assert client.get("/tesoreria/fornitori/08888888888/estratto", params={"anni": "2026"}).json()["saldo"] == 0
    assert client.put("/tesoreria/carte/nomi", json={"nome_carta": "BAR CENTRALE", "piva": None,
                                                     "scontrino": True}).json()["scontrino"] is False


def test_assegni_emessi_e_versati_assegnati_al_fornitore(client, Sessione):
    """Assegno emesso senza beneficiario e assegno del fornitore versato (rimborso di una nota di credito): proposti per
    importo, assegnati a mano dai Movimenti o dalla lista da assegnare, entrano nell'estratto. Dati sintetici."""
    from app.services.tesoreria_estratto import e_rimborso
    assert e_rimborso("Vers. ass. banc. fuori piazza note di credito gelati")
    _importa(client, zip_fatture([
        ("1", date(2026, 3, 2), fattura_xml("09999999999", "Gelati Srl", "G1", "2026-03-01", "300.00")),
        ("2", date(2026, 3, 6), fattura_xml("09999999999", "Gelati Srl", "NC1", "2026-03-05", "50.00", tipo="TD04")),
    ]))
    with Sessione() as db:
        conto = TesoreriaConto(codice="CC", nome="Conto", tipo="conto", iban="IT00X0000000000000000000001")
        db.add(conto)
        db.flush()
        assegno = TesoreriaMovimento(conto_id=conto.id, data_contabile=date(2026, 3, 10), importo=Decimal("-300.00"),
                                     descrizione="Vs assegno n.", causale_abi="13//00", impronta="H:A1")
        versato = TesoreriaMovimento(conto_id=conto.id, data_contabile=date(2026, 3, 20), importo=Decimal("50.00"),
                                     descrizione="Vers. ass. banc. note di credito gelati", controparte="HOTEL DU PARC SNC",
                                     causale_abi="02//20", impronta="H:V1")
        db.add_all([assegno, versato])
        db.commit()
        id_assegno, id_versato = assegno.id, versato.id

    d = client.get("/tesoreria/fornitori/da-assegnare").json()
    riga = next(r for r in d["righe"] if r["movimento_id"] == id_assegno)
    assert riga["tipo"] == "assegno" and riga["fornitori"][0]["piva"] == "09999999999"
    assert riga["fornitori"][0]["motivo"] == "Fattura G1 del 01/03/2026"
    assert {"piva": "09999999999", "nome": "Gelati Srl"} in d["fornitori"]
    assert client.get("/tesoreria/fornitori").json()["n_da_assegnare"] == 1

    m = client.get(f"/tesoreria/fornitori/movimenti/{id_versato}").json()
    assert (m["entrata"], m["attuale"], m["manuale"]) == (True, None, False)
    assert m["proposte"] == [{"piva": "09999999999", "nome": "Gelati Srl", "motivo": "Nota di credito NC1 del 05/03/2026"}]

    for mov_id in (id_assegno, id_versato):
        assert client.put(f"/tesoreria/fornitori/movimenti/{mov_id}", json={"piva": "09999999999"}).status_code == 200
    m = client.get(f"/tesoreria/fornitori/movimenti/{id_versato}").json()
    assert m["attuale"]["nome"] == "Gelati Srl" and m["manuale"]
    e = client.get("/tesoreria/fornitori/09999999999/estratto", params={"anni": "2026"}).json()
    assert e["saldo"] == 0          # 300 fattura − 50 nota − 300 assegno + 50 rimborso versato
    assert [r["tipo"] for r in e["anni"][0]["righe"]].count("entrata") == 1
    assert client.get("/tesoreria/fornitori").json()["n_da_assegnare"] == 0
    with Sessione() as db:          # il nome di chi versa (entrata) non diventa un nome in banca del fornitore
        from app.models.tesoreria import TesoreriaFornitoreBanca
        assert db.query(TesoreriaFornitoreBanca).count() == 0


def test_pagamenti_possibili_che_non_sono_del_fornitore(client, Sessione):
    """"Pagamenti forse di questo fornitore": le restituzioni a clienti non si propongono; «Non sono suoi» li toglie
    (di nessun fornitore) e può dare la categoria. Dati sintetici."""
    from app.models.tesoreria import TesoreriaCategoria
    _importa(client, zip_fatture([("1", date(2026, 3, 1), fattura_xml("05555555555", "Marco Verdi", "1", "2026-03-01",
                                                                     "100.00"))]))
    _uscita(Sessione, date(2026, 3, 10), "-50.00", "Marco Rossi")
    _uscita(Sessione, date(2026, 3, 11), "-60.00", "Marcolini Anna")
    with Sessione() as db:
        rest = db.query(TesoreriaCategoria).filter_by(codice="restituzioni_clienti").first()
        if rest is None:
            rest = TesoreriaCategoria(codice="restituzioni_clienti", nome="Restituzioni a clienti", tipo="uscita")
            db.add(rest)
            db.flush()
        db.query(TesoreriaMovimento).filter_by(controparte="Marcolini Anna").update({"categoria_id": rest.id})
        db.commit()
        rest_id = rest.id
    e = client.get("/tesoreria/fornitori/05555555555/estratto").json()
    assert [(p["controparte"], len(p["movimenti"])) for p in e["possibili"]] == [("Marco Rossi", 1)]
    ids = e["possibili"][0]["movimenti"]
    assert client.post("/tesoreria/fornitori/05555555555/non-suoi", json={"movimenti": [999]}).status_code == 404
    assert client.post("/tesoreria/fornitori/05555555555/non-suoi",
                       json={"movimenti": ids, "categoria_id": 99999}).status_code == 400
    r = client.post("/tesoreria/fornitori/05555555555/non-suoi", json={"movimenti": ids, "categoria_id": rest_id})
    assert r.status_code == 200, r.text
    assert client.get("/tesoreria/fornitori/05555555555/estratto").json()["possibili"] == []
    with Sessione() as db:
        m = db.get(TesoreriaMovimento, ids[0])
        assert (m.categoria_id, m.categoria_manuale) == (rest_id, True)


def test_import_fattura_singola_intestata_al_codice_fiscale(client):
    """Fattura .xml caricata da sola (non nello ZIP dell'AdE), cliente con il solo codice fiscale (v4.50.1)."""
    xml = fattura_xml("05555555555", "Notaio Bianchi", "26", "2026-01-26", "1220.00").replace(
        f"<IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>{KM}</IdCodice></IdFiscaleIVA>".encode(),
        f"<CodiceFiscale>{KM}</CodiceFiscale>".encode())
    a, k = _importa(client, xml, "IT05555555555_n.xml")
    assert (a["nome_file"], a["n_nuove"], k["n_nuove"]) == ("IT05555555555_n.xml.zip", 1, 1)
    f = client.get("/tesoreria/fatture", params={"q": "bianchi"}).json()["fatture"][0]
    assert client.get(f"/tesoreria/fatture/{f['id']}/documento").status_code == 200
    # la stessa fattura arrivata poi in uno ZIP del portale: riconosciuta (P.IVA + numero + data), non doppia
    a2 = client.post("/tesoreria/fatture/anteprima",
                     files={"file": ("t.zip", zip_fatture([("77", date(2026, 1, 27), xml)]), "application/zip")}).json()
    assert a2["n_nuove"] == 0 and a2["n_doppie_documento"] == 1


# ── PDF delle fatture estere allegati alle autofatture (v4.57.0) ────────────────

def _pdf(righe) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i, r in enumerate(righe):
        c.drawString(40, 800 - 16 * i, r)
    c.save()
    return buf.getvalue()


def _zip(voci) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nome, dati in voci:
            z.writestr(nome, dati)
    return buf.getvalue()


def test_lettura_date_numeri_importi_del_pdf():
    from app.services.tesoreria_fatture_pdf import coda_numero, leggi_testo
    t = leggi_testo("Numero fattura: 5700012345\nData fattura 31 ott 2026\nTotale 1.234,56 €\n"
                    "Date of issue October 10, 2026 · $20.00 USD · 23 ottobre 2026 · 05/03/2026")
    assert {date(2026, 10, 31), date(2026, 10, 10), date(2026, 10, 23), date(2026, 3, 5)} <= t.date
    assert Decimal("1234.56") in t.importi and Decimal("20.00") in t.importi
    assert "5700012345" in t.cifre
    assert coda_numero("7-0033") == "0033" and coda_numero("12345") == "12345" and coda_numero("A-12") is None
    assert coda_numero("6gnb0ohi") == "6GNB0OHI" and coda_numero("ABCDE") is None


def test_numeri_spezzati_e_con_lettere():
    """Casi visti nei PDF veri: OpenAI separa le due parti del numero con un carattere nullo e lo studio le scrive
    unite ("D9641757\x000031" → "70031"); i venditori Amazon hanno numeri con lettere (IT60006GNB0OHI → "6GNB0OHI")."""
    from app.services.tesoreria_fatture_pdf import abbina, leggi_testo
    af = lambda n, d, imp="17.30": SimpleNamespace(fatture_collegate=[{"numero": n, "data": d}], imponibile=Decimal(imp))  # noqa: E731
    openai, amazon, altra = af("70031", "2026-08-10"), af("6GNB0OHI", "2026-05-26", "28.68"), af("70032", "2026-09-10")
    t = leggi_testo("Invoice number D9641757\x000031\nDate of issue August 10, 2026\n$20.00")
    assert abbina([openai, amazon, altra], t)[0] is openai
    t = leggi_testo("Data di fatturazione 26 maggio 2026\nNumero fattura IT60006GNB0OHI\nTotale € 28,68")
    assert abbina([openai, amazon, altra], t)[0] is amazon


def test_pdf_esteri_abbinati_alle_autofatture(client):
    anno = OGGI.year - 1
    _importa(client, zip_fatture([
        ("1", date(anno, 11, 12), fattura_xml("IE111", "Pubblicita Ltd", "10/1", f"{anno}-11-12", "10.78", tipo="TD17",
                                              paese="IE", collegata=("12345", f"{anno}-10-31"))),
        ("2", date(anno, 11, 12), fattura_xml("IE111", "Pubblicita Ltd", "10/2", f"{anno}-11-12", "56.91", tipo="TD17",
                                              paese="IE", collegata=("67890", f"{anno}-10-31"))),
        # data sbagliata nell'autofattura: abbinata per numero lungo + imponibile
        ("3", date(anno, 11, 12), fattura_xml("IE222", "Social Ltd", "10/3", f"{anno}-11-12", "354.84", tipo="TD17",
                                              paese="IE", collegata=("30038", f"{anno}-10-01"))),
        ("4", date(anno, 11, 12), fattura_xml("US333", "Chat Llc", "10/4", f"{anno}-11-12", "21.79", tipo="TD16",
                                              paese="US", collegata=("7-0033", f"{anno}-10-10"))),
    ]))
    ids = {f["numero"]: f["id"] for f in client.get("/tesoreria/fatture").json()["fatture"]}
    p1 = _pdf(["Invoice", "Numero fattura: 5700012345", f"Data fattura 31 ott {anno}", "Totale 8,84 €"])
    p2 = _pdf(["Invoice", "Numero fattura: 5700067890", f"Data fattura 31 ott {anno}", "Totale 46,65 €"])
    p3 = _pdf(["Pagamento effettuato 290,85 €", f"Data pagamento/fattura 9 ott {anno}",
               "ID della transazione 28971907682494021-28788214157530038"])
    p4 = _pdf([f"Invoice number D9641757 0033 Date of issue October 10, {anno}", "Total $20.00"])
    altro = _pdf(["Avviso TARI", f"Scadenza 16/12/{anno}", "Importo 1.000,00"])
    cartella = _zip([("2026/p1.pdf", p1), ("2026/p2.pdf", p2), ("2026/tari.pdf", altro), ("2026/note.txt", b"x")])
    r = client.post("/tesoreria/fatture/pdf-esteri", files=[
        ("files", ("drive.zip", cartella, "application/zip")), ("files", ("meta.pdf", p3, "application/pdf")),
        ("files", ("openai.pdf", p4, "application/pdf"))])
    assert r.status_code == 200, r.text
    r = r.json()
    assert sorted((a["nome"], a["numero"]) for a in r["abbinati"]) == [
        ("meta.pdf", "10/3"), ("openai.pdf", "10/4"), ("p1.pdf", "10/1"), ("p2.pdf", "10/2")]
    assert r["ignorati"] == ["note.txt"] and r["gia_presenti"] == []
    assert [d["nome"] for d in r["da_abbinare"]] == ["tari.pdf"] and r["token"]

    # ricaricare la cartella non crea doppioni
    r2 = client.post("/tesoreria/fatture/pdf-esteri", files=[("files", ("drive.zip", cartella, "application/zip"))]).json()
    assert sorted(r2["gia_presenti"]) == ["p1.pdf", "p2.pdf"] and r2["abbinati"] == []
    assert [d["nome"] for d in r2["da_abbinare"]] == ["tari.pdf"]      # non salvato: torna da abbinare

    # il PDF compare nella fattura e si apre nel browser
    d = client.get(f"/tesoreria/fatture/{ids['10/1']}/documento").json()
    assert [p["nome"] for p in d["pdf_esteri"]] == ["p1.pdf"]
    f = client.get(f"/tesoreria/fatture/pdf-esteri/{d['pdf_esteri'][0]['id']}/file")
    assert f.status_code == 200 and f.content == p1 and f.headers["content-type"] == "application/pdf"
    assert client.get(f"/tesoreria/fatture/{ids['10/1']}").json()["pdf_esteri"][0]["abbinamento"] == "automatico"

    # abbinamento a mano del PDF rimasto in sospeso, poi eliminazione
    lista = client.get("/tesoreria/fatture/pdf-esteri/autofatture").json()
    assert {x["numero"]: x["ha_pdf"] for x in lista} == {"10/1": True, "10/2": True, "10/3": True, "10/4": True}
    storico = client.get("/tesoreria/fatture/pdf-esteri/storico").json()
    assert sorted((x["nome"], x["numero"], x["abbinamento"]) for x in storico) == [
        ("meta.pdf", "10/3", "automatico"), ("openai.pdf", "10/4", "automatico"),
        ("p1.pdf", "10/1", "automatico"), ("p2.pdf", "10/2", "automatico")]
    assert storico[0]["fattura_id"] and storico[0]["fornitore"] and storico[0]["created_at"]
    k = client.post("/tesoreria/fatture/pdf-esteri/assegna",
                    json={"token": r["token"], "chiave": r["da_abbinare"][0]["chiave"], "fattura_id": ids["10/2"]})
    assert k.status_code == 200, k.text
    assert client.post("/tesoreria/fatture/pdf-esteri/assegna",
                       json={"token": r["token"], "chiave": r["da_abbinare"][0]["chiave"], "fattura_id": ids["10/2"]}).status_code == 410
    pdf2 = client.get(f"/tesoreria/fatture/{ids['10/2']}").json()["pdf_esteri"]
    assert [(p["nome"], p["abbinamento"]) for p in pdf2] == [("p2.pdf", "automatico"), ("tari.pdf", "manuale")]
    assert client.delete(f"/tesoreria/fatture/pdf-esteri/{pdf2[1]['id']}").status_code == 400
    assert client.delete(f"/tesoreria/fatture/pdf-esteri/{pdf2[1]['id']}", params={"conferma": True}).status_code == 200
    assert len(client.get(f"/tesoreria/fatture/{ids['10/2']}").json()["pdf_esteri"]) == 1


def test_pdf_estero_ambiguo_o_allegato_a_mano(client):
    anno = OGGI.year - 1
    _importa(client, zip_fatture([
        ("1", date(anno, 6, 5), fattura_xml("IE111", "Ads Ltd", "5/1", f"{anno}-06-05", "122.00", tipo="TD17",
                                            paese="IE", collegata=("00111", f"{anno}-05-31"))),
        ("2", date(anno, 6, 5), fattura_xml("IE111", "Ads Ltd", "5/2", f"{anno}-06-05", "122.00", tipo="TD17",
                                            paese="IE", collegata=("99111", f"{anno}-05-31"))),
        ("3", date(anno, 6, 5), fattura_xml("03333333333", "Arredi Spa", "77", f"{anno}-06-05", "122.00")),
    ]))
    ids = {f["numero"]: f["id"] for f in client.get("/tesoreria/fatture").json()["fatture"]}
    # il PDF contiene entrambi i numeri citati, stessa data e stesso importo: nessuna scelta automatica
    p = _pdf(["Fatture 4400111 e 5599111", f"del 31/05/{anno}", "Totale 100,00"])
    r = client.post("/tesoreria/fatture/pdf-esteri", files=[("files", ("doppio.pdf", p, "application/pdf"))]).json()
    assert r["abbinati"] == [] and sorted(r["da_abbinare"][0]["candidate"]) == sorted([ids["5/1"], ids["5/2"]])
    assert r["da_abbinare"][0]["nota"] == "più autofatture compatibili"
    # allegato dalla scheda: solo autofatture estere, solo PDF, niente doppioni
    singolo = _pdf(["Fattura originale"])
    assert client.post(f"/tesoreria/fatture/{ids['77']}/pdf-estero",
                       files={"file": ("a.pdf", singolo, "application/pdf")}).status_code == 400
    assert client.post(f"/tesoreria/fatture/{ids['5/1']}/pdf-estero",
                       files={"file": ("a.txt", b"testo", "text/plain")}).status_code == 400
    assert client.post(f"/tesoreria/fatture/{ids['5/1']}/pdf-estero",
                       files={"file": ("a.pdf", singolo, "application/pdf")}).status_code == 200
    assert client.post(f"/tesoreria/fatture/{ids['5/2']}/pdf-estero",
                       files={"file": ("a.pdf", singolo, "application/pdf")}).status_code == 409
    utente_corrente["u"] = VIEWER
    assert client.post("/tesoreria/fatture/pdf-esteri", files=[("files", ("x.pdf", singolo, "application/pdf"))]).status_code == 403


def test_riga_di_stato_degli_import(client):
    """Import e saldi (v4.58.0): una voce per import ricorrente, con la sezione della pagina e l'ultimo dato."""
    anno = OGGI.year - 1
    _importa(client, zip_fatture([("1", date(anno, 3, 5), fattura_xml("IE1", "Ads Ltd", "3/1", f"{anno}-03-05", "12.20",
                                                                     tipo="TD17", paese="IE", collegata=("12345", f"{anno}-02-28")))]))
    r = client.get("/tesoreria/import-stato")
    assert r.status_code == 200, r.text
    voci = {v["codice"]: v for v in r.json()}
    assert {"banca", "fatture_ade", "pdf_esteri", "passcom"} <= set(voci)
    assert voci["fatture_ade"]["sezione"] == "fatture" and voci["fatture_ade"]["ultimo"] == f"{anno}-03-05"
    assert voci["banca"]["ultimo"] is None and voci["banca"]["sezione"] == "banca"
    assert all(v["stato"] in ("in_ritardo", "da_fare", "fatta") for v in voci.values())
