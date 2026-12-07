"""Estratti conto dei fornitori: regole pure (services/tesoreria_estratto.py). Dati sintetici."""
import os
import sys
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.tesoreria_estratto import (  # noqa: E402
    Fornitore, Riga, aggiungi_apertura, aggiungi_chiusure, fatture_pagate_dopo, assegna_movimenti, contanti_presunti, e_rimborso, estratto,
    nota_pagamento_senza_fattura, possibili_pagamenti, riga_entrata, riga_movimento, righe_fattura, causale_breve,
    assegna_marketplace, e_marketplace, ordine_nel_movimento, pareggi, riga_scontrino,
)
from app.services.tesoreria_carte_attribuzione import FatturaCandidata  # noqa: E402

D = Decimal


def mov(i, controparte, testo="", abi="26//11", importo="-100.00", giorno=date(2026, 3, 1)):
    return SimpleNamespace(id=i, controparte=controparte, testo=testo, causale_abi=abi, importo=D(importo), data=giorno)


def fatt(numero="1", totale="122.00", tipo="TD01", ritenuta=None, imponibile="100.00", giorno=date(2026, 2, 1)):
    return SimpleNamespace(id=1, impronta=f"SDI:{numero}", numero=numero, data_documento=giorno, totale=D(totale),
                           tipo_documento=tipo, ritenuta=D(ritenuta) if ritenuta else None, imponibile=D(imponibile),
                           autofattura=tipo in ("TD16", "TD17", "TD18", "TD19", "TD20"),
                           nota_credito=tipo in ("TD04", "TD08"))


FORNITORI = [
    Fornitore("01", "HOTEL DU PARC SNC"), Fornitore("02", "HOTELPERFORMANCE S.R.L."),
    Fornitore("03", "Hotel and Meeting Center Gross di Regina Hotel srl"),
    Fornitore("04", "Pesce Fresco Srl", iban={"IT60X0542811101000000123456"}),
    Fornitore("05", "Pesce Azzurro Snc"), Fornitore("06", "A2A Energia SpA", alias={"A2A"}),
    Fornitore("07", "Mario Rossi Ferramenta"), Fornitore("08", "Rossi Mario Impianti"),
]


def test_assegna_movimenti_per_regola():
    movimenti = [
        mov(1, "Hotel Du Parc Snc"),                                     # parole identiche battono il troncamento
        mov(2, "PESCE", testo="Iban beneficiario: IT60 X054 2811 1010 0000 0123 456"),   # IBAN prima del nome
        mov(3, "PESCE"),                                                 # due Pesce, nessun IBAN: ambiguo
        mov(4, "A2A SPA", abi="31//22"),                                 # alias imparato
        mov(5, "ROSSI MARIO"),                                           # due fornitori con le stesse parole
        mov(6, "Ditta sconosciuta"),
        mov(7, "Hotel Du Parc Snc"),                                     # scelto a mano: nessun fornitore
        mov(8, "Pesce Fresco Srl"),                                      # abbinamento con una scadenza
    ]
    assegnati, ambigui = assegna_movimenti(FORNITORI, movimenti, manuali={7: None}, da_abbinamenti={8: "05"})
    assert assegnati == {1: ("01", "nome"), 2: ("04", "iban"), 4: ("06", "alias"), 8: ("05", "abbinamento")}
    assert ambigui == {3: ["04", "05"], 5: ["07", "08"]}
    # restituzioni ai clienti: solo prove certe (IBAN, alias, a mano, abbinamento), mai la somiglianza del nome
    rimborsi = [mov(11, "Hotel Du Parc Snc"), mov(12, "A2A SPA", abi="31//22"),
                mov(13, "PESCE", testo="Iban beneficiario: IT60 X054 2811 1010 0000 0123 456")]
    assegnati, ambigui = assegna_movimenti(FORNITORI, rimborsi, manuali={}, da_abbinamenti={}, solo_certi={11, 12, 13})
    assert assegnati == {12: ("06", "alias"), 13: ("04", "iban")} and ambigui == {}


def test_righe_fattura():
    f = fatt()
    assert [(r.tipo, r.avere, r.dare) for r in righe_fattura(f, D("122.00"), False)] == [("fattura", D("122.00"), 0)]
    # rata più bassa del totale (Sky): differenza in Dare
    r = righe_fattura(fatt(totale="724.68"), D("120.56"), False)
    assert [(x.tipo, x.avere, x.dare) for x in r] == [("fattura", D("724.68"), 0), ("non_dovuto", 0, D("604.12"))]
    assert "da pagare 120,56 €" in r[1].descrizione
    # omaggio senza rivalsa: tutto in Dare
    r = righe_fattura(fatt(totale="54.11"), D("54.11"), True)
    assert r[1].dare == D("54.11") and r[1].descrizione.startswith("Omaggio")
    # ritenuta d'acconto
    r = righe_fattura(fatt(totale="1220.00", ritenuta="200.00"), D("1020.00"), False)
    assert r[1].dare == D("200.00") and r[1].descrizione.startswith("Ritenuta")
    # nota di credito in Dare; integrazione estera all'imponibile; altre autofatture escluse
    assert righe_fattura(fatt(tipo="TD04", totale="50.00"), D("-50.00"), False)[0].dare == D("50.00")
    assert righe_fattura(fatt(tipo="TD17", totale="122.00"), D("0"), False)[0].avere == D("100.00")
    assert righe_fattura(fatt(tipo="TD20"), D("0"), False) == []
    # fattura (TD01) con importo negativo = nota di credito in Dare
    r = righe_fattura(fatt(totale="-2555.76"), D("-2555.76"), False)
    assert [(x.tipo, x.dare, x.avere) for x in r] == [("nota_credito", D("2555.76"), 0)]
    assert "importo negativo" in r[0].descrizione


def test_estratto_per_anni_con_saldo_iniziale():
    righe = [Riga("a", date(2025, 3, 1), "fattura", "F1", avere=D("100")),
             Riga("b", date(2025, 4, 1), "banca", "B1", dare=D("60")),
             Riga("c", date(2026, 1, 10), "fattura", "F2", avere=D("50")),
             Riga("d", date(2026, 1, 10), "banca", "B2", dare=D("90")),     # stesso giorno: prima la fattura
             Riga("e", date(2027, 5, 1), "fattura", "F3", avere=D("10"))]
    e = estratto(righe, [2025, 2027])                                       # anni non consecutivi
    assert e["anni_disponibili"] == [2025, 2026, 2027] and e["saldo"] == D("10")
    a25, a27 = e["anni"]
    assert (a25["saldo_iniziale"], a25["dare"], a25["avere"], a25["saldo_finale"]) == (0, D("60"), D("100"), D("40"))
    assert [s for _, s in a25["righe"]] == [D("100"), D("40")]
    assert (a27["saldo_iniziale"], a27["saldo_finale"]) == (D("0"), D("10"))
    assert [r.chiave for r, _ in estratto(righe, [2026])["anni"][0]["righe"]] == ["c", "d"]


def test_nota_pagamento_senza_fattura_e_possibili():
    righe = righe_fattura(fatt(totale="122.00"), D("122.00"), False)
    righe += [riga_movimento(mov(1, "X", importo="-122.00", giorno=date(2026, 3, 1)), "nome"),
              riga_movimento(mov(2, "X", importo="-500.00"), "nome"),
              riga_movimento(mov(3, "X", abi="31//48", importo="-77.00"), "nome"),       # Ri.Ba.: niente nota
              riga_movimento(mov(4, "X", importo="-9.00"), "nome_debole")]
    nota_pagamento_senza_fattura(righe)
    note = {r.movimento_id: r.note for r in righe if r.tipo == "banca"}
    assert note[1] == [] and len(note[2]) == 1 and note[3] == []
    assert any("somiglianza" in n for n in note[4])
    a2a = Fornitore("06", "A2A Energia SpA")
    gruppi = possibili_pagamenti(a2a, [mov(1, "A2A SPA"), mov(2, "A2A SPA"), mov(3, "Energia Pulita"), mov(4, "A2A SPA")],
                                 assegnati={4: ("09", "nome")}, ambigui={}, manuali={})
    assert [(g["nome"], len(g["movimenti"])) for g in gruppi] == [("A2A", 2)]


def test_causale_breve():
    t = ("Bonifico tramite Internet Banking *BAGNI PEPPO SNC DI DELLAsaldo FT 10 ID.BON:0899500025583034486832067750IT "
         "Info aggiuntive: Codice Riferimento Operazione")
    assert causale_breve(t) == "BAGNI PEPPO SNC DI DELLAsaldo FT 10"


def test_rimborsi_del_fornitore():
    assert e_rimborso("RESO PER ACCREDITO ERRATO SU FT 98 DEL 31 AGOSTO")
    assert e_rimborso("restituzione pagamento doppio fattura n. 200")
    assert e_rimborso("RIMBORSO PER ERRATO BONIFICO FT 232")
    assert e_rimborso("Bonifico a vs favore RESO PER DOPPIO ADDEBITO")
    assert not e_rimborso("CAPARRA PER SOGGIORNO PRESSO HOTEL DU PARC A NOME MARCO")
    assert not e_rimborso("giroconto per versamento assegno su conto errato")
    assert not e_rimborso("FATTURA DEL 3 7 2026 RIADDEBITO SPESE")
    r = riga_entrata(mov(9, "Fornitore X", testo="RESO FT 98", importo="125.00", giorno=date(2026, 9, 24)), "nome")
    assert (r.tipo, r.avere, r.dare, r.chiave) == ("entrata", D("125.00"), 0, "M:9")


def test_contanti_presunti():
    f = fatt(totale="211.00", giorno=date(2025, 6, 30))
    contanti, bonifico = SimpleNamespace(tipo_pagamento="CONTANTI"), SimpleNamespace(tipo_pagamento="BONIFICO")
    r = contanti_presunti(f, D("211.00"), [contanti], True, False, False)
    assert (r.tipo, r.dare, r.chiave) == ("contanti", D("211.00"), "Q:SDI:1")
    assert contanti_presunti(f, D("211.00"), [contanti], False, False, False) is None     # aperta in Passcom
    assert contanti_presunti(f, D("211.00"), [contanti], True, True, False) is None      # già collegata (Cassa/mano)
    assert contanti_presunti(f, D("211.00"), [contanti], True, False, True) is None      # pagamenti in banca vicini
    assert contanti_presunti(f, D("211.00"), [contanti, bonifico], True, False, False) is None
    assert contanti_presunti(f, D("0"), [contanti], True, False, False) is None          # nulla da pagare


def test_chiusura_anno_precedente():
    righe = [Riga("a", date(2024, 3, 1), "fattura", "F1", avere=D("100")),
             Riga("b", date(2025, 3, 1), "fattura", "F2", avere=D("50")),
             Riga("c", date(2025, 4, 1), "banca", "B1", dare=D("80")),
             Riga("d", date(2026, 2, 1), "fattura", "F3", avere=D("30"))]
    aggiungi_chiusure(righe, {2025, 2026})
    z25, z26 = [r for r in righe if r.tipo == "chiusura"]
    assert (z25.data, z25.dare, z25.avere) == (date(2024, 12, 31), D("100"), 0)
    assert (z26.data, z26.dare, z26.avere) == (date(2025, 12, 31), 0, D("30"))         # pagato in più: in Avere
    e = estratto(righe, [2025, 2026])
    assert [b["saldo_iniziale"] for b in e["anni"]] == [0, 0] and e["saldo"] == D("30")
    assert e["anni"][0]["righe"][-1][0].tipo == "chiusura" and e["anni"][0]["saldo_finale"] == 0
    # anno senza saldo precedente: nessuna riga
    righe = [Riga("a", date(2026, 3, 1), "fattura", "F1", avere=D("100"))]
    aggiungi_chiusure(righe, {2026})
    assert len(righe) == 1


def test_saldo_di_apertura():
    """Prima dell'apertura solo consultazione: saldo azzerato e riaperto con Passcom + fatture pagate dopo."""
    ap = date(2026, 1, 1)
    righe = [Riga("f1", date(2025, 3, 1), "fattura", "Fattura n. 1 del 01/03/2025", avere=D("500"), fattura_id=1),
             Riga("f2", date(2025, 12, 20), "fattura", "Fattura n. 2 del 20/12/2025", avere=D("80"), fattura_id=2),
             Riga("m1", date(2026, 1, 15), "banca", "B", dare=D("80")),          # paga la ft 2 dopo l'apertura
             Riga("f3", date(2026, 2, 1), "fattura", "Fattura n. 3 del 01/02/2026", avere=D("40"), fattura_id=3),
             Riga("m2", date(2026, 2, 10), "banca", "B", dare=D("40"))]          # di una fattura dopo: non conta
    righe[0].note.append("da togliere")
    assert [(f.fattura_id, d) for f, d in fatture_pagate_dopo(righe, ap)] == [(2, D("80"))]
    aggiungi_apertura(righe, ap, [("7", D("30.00"))])
    z = next(r for r in righe if r.tipo == "chiusura")
    a = next(r for r in righe if r.tipo == "apertura")
    assert (z.data, z.dare, z.prima_apertura) == (date(2025, 12, 31), D("580"), True)
    assert (a.data, a.avere, a.prima_apertura) == (ap, D("110.00"), False)
    assert "ft 7 aperta in Passcom" in a.descrizione and "ft n. 2 del 20/12/2025 pagata dopo" in a.descrizione
    assert righe[0].prima_apertura and righe[0].note == []
    e = estratto(righe, [2025, 2026])
    assert e["anni"][0]["saldo_finale"] == 0 and e["anni"][1]["saldo_iniziale"] == 0
    assert e["anni"][1]["righe"][0][0].tipo == "apertura" and e["saldo"] == D("30.00")


def test_rate_che_citano_la_fattura_prima_dell_apertura():
    """Affitto 2025 pagato a rate nel 2026 con il numero in causale ('FT 4-1', 'saldo ft 4/1'): entra nell'apertura."""
    ap = date(2026, 1, 1)
    righe = [Riga("f", date(2025, 11, 27), "fattura", "Fattura n. 4/1 del 27/11/2025", avere=D("158600"), fattura_id=1),
             Riga("a", date(2026, 3, 10), "banca", "Bonifico – saldo ft 4/1 seconda rata", dare=D("30000")),
             Riga("b", date(2026, 7, 6), "banca", "Bonifico – SALDO FINALE FT 4-1 AFFIT", dare=D("38600")),
             Riga("c", date(2026, 7, 13), "banca", "Bonifico – RIADDEBITO COSTI ft 14/12", dare=D("500"))]
    assert [(f.fattura_id, d) for f, d in fatture_pagate_dopo(righe, ap)] == [(1, D("68600"))]
    # numero troppo corto: nessuna citazione
    corta = [Riga("f", date(2025, 11, 1), "fattura", "Fattura n. 7 del 01/11/2025", avere=D("90"), fattura_id=1),
             Riga("a", date(2026, 2, 1), "banca", "Bonifico – ft 7 e altre", dare=D("50"))]
    assert fatture_pagate_dopo(corta, ap) == []
    # la numerazione riparte ogni anno: 'FT 112' del 2026 paga la ft 112 del 2026, non quella del 2025
    stesso = [Riga("f", date(2025, 4, 22), "fattura", "Fattura n. 112 del 22/04/2025", avere=D("851.56"), fattura_id=1),
              Riga("g", date(2026, 4, 2), "fattura", "Fattura n. 112 del 02/04/2026", avere=D("6100"), fattura_id=2),
              Riga("a", date(2026, 4, 14), "banca", "Bonifico – saldo rata 1 di 2 FT 112", dare=D("3050"))]
    assert fatture_pagate_dopo(stesso, ap) == []
    # numero lungo anche senza 'FT' (SDD con importo uguale ogni mese): la ft di dicembre pagata a febbraio
    mensile = [Riga("f", date(2025, 12, 17), "fattura", "Fattura n. INR1571868 del 17/12/2025", avere=D("609.50"),
                    fattura_id=1),
               Riga("g", date(2026, 1, 17), "fattura", "Fattura n. INR0124085 del 17/01/2026", avere=D("609.50"),
                    fattura_id=2),
               Riga("a", date(2026, 2, 2), "banca", "Addebito SEPA – SDD INR1571868, ALD AUTOMOTIVE", dare=D("609.50"))]
    assert [(f.fattura_id, d) for f, d in fatture_pagate_dopo(mensile, ap)] == [(1, D("609.50"))]
    # numero corto senza 'FT': nessuna citazione (un '112' qualsiasi in causale non basta)
    corto = [Riga("f", date(2025, 12, 1), "fattura", "Fattura n. 112 del 01/12/2025", avere=D("50"), fattura_id=1),
             Riga("a", date(2026, 1, 5), "banca", "Bonifico – ordine 112 cliente", dare=D("30"))]
    assert fatture_pagate_dopo(corto, ap) == []
    # fattura sbagliata di dicembre stornata a gennaio con una nota di credito: entra nell'apertura come "stornata"
    stornata = [Riga("f", date(2025, 12, 31), "fattura", "Fattura n. 2025-VD-7560 del 31/12/2025", avere=D("2555.76"),
                     fattura_id=1),
                Riga("n", date(2026, 1, 31), "nota_credito", "Nota di credito n. 2026-VD-523 del 31/01/2026",
                     dare=D("2555.76"), fattura_id=2)]
    insieme = set()
    assert [(f.fattura_id, d) for f, d in fatture_pagate_dopo(stornata, ap, insieme)] == [(1, D("2555.76"))]
    assert insieme == {1}
    aggiungi_apertura(stornata, ap, [])
    a = next(r for r in stornata if r.tipo == "apertura")
    assert a.avere == D("2555.76") and "stornata dopo con nota di credito" in a.descrizione
    # ...ma una rata pagata prima che esista la ft 112 del 2026 è ancora della ft 112 del 2025
    stesso[2] = Riga("a", date(2026, 1, 20), "banca", "Bonifico – saldo FT 112", dare=D("851.56"))
    assert [(f.fattura_id, d) for f, d in fatture_pagate_dopo(stesso, ap)] == [(1, D("851.56"))]



def test_fattura_con_sezionale_citata_col_solo_progressivo():
    """'3/1321' del 2025 pagata nel 2026 con 'Saldo Ft 1321': entra nell'apertura anche se una fattura del 2026 ha lo
    stesso importo (il ripiego per importo la dava a quella); il progressivo senza 'FT' non basta."""
    ap = date(2026, 1, 1)
    righe = [Riga("f", date(2025, 12, 30), "fattura", "Fattura n. 3/1321 del 30/12/2025", avere=D("1159"), fattura_id=1),
             Riga("v", date(2025, 3, 28), "fattura", "Fattura n. 3/383 del 28/03/2025", avere=D("61"), fattura_id=2),
             Riga("g", date(2026, 1, 27), "fattura", "Fattura n. 3/54 del 27/01/2026", avere=D("1159"), fattura_id=3),
             Riga("a", date(2026, 3, 13), "banca", "Bonifico – Saldo Ft 1321", dare=D("1159")),
             Riga("b", date(2026, 3, 13), "banca", "Bonifico – saldo FT 383", dare=D("61")),
             Riga("c", date(2026, 4, 9), "banca", "Bonifico – Saldo FT 3/54 del 27-01-26", dare=D("1159"))]
    assert sorted((f.fattura_id, d) for f, d in fatture_pagate_dopo(righe, ap)) == [(1, D("1159")), (2, D("61"))]
    senza_ft = [Riga("f", date(2025, 12, 30), "fattura", "Fattura n. 3/1321 del 30/12/2025", avere=D("50"), fattura_id=1),
                Riga("a", date(2026, 3, 13), "banca", "Bonifico – ordine 1321", dare=D("20"))]
    assert fatture_pagate_dopo(senza_ft, ap) == []


AMZN = "SDD Core - Richiesta Incasso SEPA 43-26 AMZN Mktp IT 4YZB77IHGFR38B3P AMAZON PAYMENTS EUROPE S.C.A."


def test_marketplace_mai_per_nome():
    """Gli addebiti di Amazon Payments non vanno al fornitore con il nome più simile ('EUROPE')."""
    fornitori = [Fornitore("09", "Europa Forniture Srl"), Fornitore("10", "Amazon Europe Spa")]
    m = mov(1, "AMAZON PAYMENTS EUROPE S.C.A.", testo=AMZN, abi="31//22")
    assert e_marketplace(m) and not e_marketplace(mov(2, "Pesce Fresco Srl"))
    assert assegna_movimenti(fornitori, [m], manuali={}, da_abbinamenti={}) == ({}, {})
    # la scelta a mano vale sempre
    assert assegna_movimenti(fornitori, [m], manuali={1: "09"}, da_abbinamenti={})[0] == {1: ("09", "manuale")}


def test_assegna_marketplace_per_importo_e_data():
    def cand(impronta, piva, giorno, importo):
        return FatturaCandidata(impronta, piva, f"Venditore {piva}", giorno, frozenset({D(importo)}), impronta)
    candidate = [
        cand("A", "11", date(2026, 5, 26), "28.68"),     # integrazione estera: data della fattura originale
        cand("B", "12", date(2026, 7, 20), "28.40"),     # stesso venditore, due fatture uguali
        cand("C", "12", date(2026, 7, 20), "28.40"),
        cand("D", "13", date(2026, 7, 24), "20.80"),     # due venditori con lo stesso importo: ambiguo
        cand("E", "14", date(2026, 7, 25), "20.80"),
        cand("F", "15", date(2026, 6, 20), "99.00"),     # troppo lontana per l'automatico, proposta
    ]
    movimenti = [
        mov(1, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-28.68", giorno=date(2026, 5, 28)),
        mov(2, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-28.40", giorno=date(2026, 7, 21)),
        mov(3, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-28.40", giorno=date(2026, 7, 21)),
        mov(4, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-20.80", giorno=date(2026, 7, 28)),
        mov(5, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-99.00", giorno=date(2026, 7, 28)),
        mov(6, "AMAZON PAYMENTS EUROPE", testo=AMZN, importo="-28.40", giorno=date(2026, 7, 22)),   # fatture già usate
    ]
    assegnati, liberi = assegna_marketplace(movimenti, candidate)
    assert assegnati == {1: ("11", "marketplace"), 2: ("12", "marketplace"), 3: ("12", "marketplace")}
    assert [c.piva for c in liberi[4]] == ["14", "13"]           # dalla più vicina
    assert [c.piva for c in liberi[5]] == ["15"]
    assert liberi[6] == []


def test_assegna_marketplace_per_numero_d_ordine():
    """Il numero d'ordine di Amazon Business ('11-26') nella causale SEPA e nell'XML della fattura vince sull'importo."""
    def cand(impronta, piva, giorno, importo):
        return FatturaCandidata(impronta, piva, f"Venditore {piva}", giorno, frozenset({D(importo)}), impronta)
    testo = "SDD Core - Richiesta Incasso SEPA 11-26 AMZN Mktp IT 6EH26HCEB4OP6FUS AMAZON PAYMENTS EUROPE S.C.A."
    assert ordine_nel_movimento(testo) == "11-26" and ordine_nel_movimento(AMZN) == "43-26"
    assert ordine_nel_movimento("SDD Core - Richiesta Incasso SEPA D01-2727921-6229461 Amazon Prime IT") is None
    candidate = [
        cand("A", "21", date(2026, 6, 1), "34.01"),     # stesso importo, stesso giorno: senza numero sarebbe ambiguo
        cand("B", "22", date(2026, 6, 1), "34.01"),
        cand("C", "23", date(2026, 3, 1), "50.00"),     # numero giusto ma troppo lontana
    ]
    ordini = {"B": {"11-26"}, "C": {"12-26"}}
    movimenti = [
        mov(1, "AMAZON PAYMENTS EUROPE", testo=testo, importo="-34.01", giorno=date(2026, 6, 3)),
        mov(2, "AMAZON PAYMENTS EUROPE", testo=testo.replace("11-26", "12-26"), importo="-50.00",
            giorno=date(2026, 6, 3)),
        mov(3, "AMAZON PAYMENTS EUROPE", testo=testo.replace("11-26", "13-26"), importo="-34.01",
            giorno=date(2026, 6, 4)),                   # senza numero nelle fatture: resta l'importo
    ]
    assegnati, liberi = assegna_marketplace(movimenti, candidate, ordini)
    assert assegnati == {1: ("22", "marketplace_ordine"), 3: ("21", "marketplace")}
    assert list(liberi) == [2]


def test_pareggi_modalita_check():
    """Modalità Check: righe che si annullano tra loro, per regola; resta quel che va messo a posto."""
    g = date(2026, 6, 30)
    def fa(k, giorno, avere, numero, fid):
        return Riga(k, giorno, "fattura", f"Fattura n. {numero} del {giorno.strftime('%d/%m/%Y')}", avere=D(avere),
                    fattura_id=fid)
    righe = [
        Riga("vecchia", date(2025, 5, 1), "fattura", "Fattura n. 1 del 01/05/2025", avere=D("50"), fattura_id=90,
             prima_apertura=True),                                                         # prima dell'apertura: fuori
        fa("F1", date(2026, 4, 2), "6100", "112", 1),                                          # due rate citano il numero
        Riga("M1", date(2026, 4, 14), "banca", "Bonifico – saldo rata 1 di 2 FT 112", dare=D("3050")),
        Riga("M2", date(2026, 6, 1), "banca", "Bonifico – saldo rata 2 di 2 FT 112", dare=D("3050")),
        fa("F2", g, "219.60", "240", 2),                                                      # collegamento certo
        Riga("S9", date(2026, 8, 5), "carta", "Pagata con Carta BCC", dare=D("219.60")),
        fa("F3", g, "98.82", "242", 3), fa("F4", date(2026, 7, 28), "291.58", "292", 4),       # Ri.Ba. per due fatture
        Riga("M3", date(2026, 8, 31), "banca", "Ri.Ba. del 31/08/2026", dare=D("390.40")),
        fa("F5", date(2026, 8, 31), "190.20", "326", 5),                                      # stesso importo
        Riga("M4", date(2026, 9, 30), "banca", "Ri.Ba. del 30/09/2026", dare=D("190.20")),
        fa("F6", date(2026, 9, 1), "122", "400", 6),                                          # con ritenuta
        Riga("F6:nd", date(2026, 9, 1), "non_dovuto", "Ritenuta d'acconto", dare=D("22"), fattura_id=6),
        Riga("M5", date(2026, 9, 20), "banca", "Bonifico – compenso", dare=D("100")),
        fa("F7", date(2026, 10, 1), "77.77", "500", 7),                                       # da mettere a posto
    ]
    p = pareggi(righe, certi={"S9": {2}})
    regole = {k: v[1] for k, v in p.items()}
    assert regole["F2"] == regole["S9"] == "collegato"
    assert regole["F1"] == regole["M1"] == regole["M2"] == "numero"
    assert regole["F5"] == regole["M4"] == "importo"
    assert regole["F3"] == regole["F4"] == regole["M3"] == "somma"
    assert regole["F6"] == regole["F6:nd"] == regole["M5"] == "importo"
    assert p["F3"][0] == p["M3"][0] != p["F5"][0]                    # stesso gruppo solo per righe che si pareggiano
    assert "F7" not in p and "vecchia" not in p


def test_scontrino_pareggia_il_pagamento():
    """Pagamento senza fattura documentato da scontrino: riga in Avere di pari importo collegata al pagamento (Check),
    e il pagamento non chiude fatture prima dell'apertura di pari importo."""
    spesa = Riga("S:7", date(2026, 6, 17), "carta", "Pagata con Carta – PARAFARMACIA", dare=D("23.58"))
    sc = riga_scontrino(spesa)
    assert (sc.chiave, sc.tipo, sc.avere, sc.dare) == ("SC:S:7", "scontrino", D("23.58"), D("0"))
    altra = Riga("F1", date(2026, 6, 1), "fattura", "Fattura n. 9 del 01/06/2026", avere=D("23.58"), fattura_id=1)
    p = pareggi([altra, spesa, sc], certi={"S:7": {"SC:S:7"}})
    assert p["S:7"] == (p["SC:S:7"][0], "collegato") and "F1" not in p
    vecchia = Riga("F0", date(2025, 12, 20), "fattura", "Fattura n. 5 del 20/12/2025", avere=D("23.58"), fattura_id=2)
    assert fatture_pagate_dopo([vecchia, spesa, sc], date(2026, 1, 1)) == []
    assert len(fatture_pagate_dopo([vecchia, spesa], date(2026, 1, 1))) == 1
