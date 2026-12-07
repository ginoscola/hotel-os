"""Estratti conto dei fornitori (Tesoreria, v4.43.0). Funzioni pure, nessun accesso DB.

L'estratto è **ricostruito** da fatture elettroniche (SDI) e pagamenti (banca, pagate a mano, carta): Passcom ha solo le
scadenze aperte dell'ultima fotografia, non lo storico, e serve da controllo (saldo aperto per lo studio).
Convenzione contabile del conto fornitore: fattura in **Avere**; pagamento, nota di credito e importo non dovuto in
**Dare**; saldo = Avere − Dare = debito verso il fornitore (negativo = pagato in anticipo, es. un proforma).

Il fornitore è la **partita IVA** (o il codice fiscale) delle sue fatture. Un pagamento in banca va al fornitore, in
quest'ordine (`assegna_movimenti`): scelta a mano → abbinamento con una scadenza (automatico o confermato) → IBAN del
beneficiario uguale a quello scritto nelle sue fatture (solo bonifici) → nome (alias imparato, poi somiglianza con
`forza_nome`: vince il nome più simile se è uno solo, altrimenti il pagamento resta "da assegnare").
Gli addebiti di Amazon Payments (venditori esterni del marketplace) non vanno mai per nome: `assegna_marketplace` li
collega al venditore per numero d'ordine (nella causale e nell'XML) o con una fattura di pari importo e data vicina,
gli altri restano "da assegnare".
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from decimal import Decimal
from typing import Optional

from app.services.tesoreria_abbinamento import forza_nome, normalizza_nome, parole
from app.utils.locale_it import formatta_euro_it

ZERO = Decimal("0.00")
TOLLERANZA = Decimal("0.01")
TIPI_INTEGRAZIONE = ("TD16", "TD17", "TD18", "TD19")   # fatture estere: unica traccia dell'acquisto
GIORNI_FATTURA_PAGAMENTO = 180                         # fatture di pari importo cercate fino a 180 gg prima del pagamento
RE_IBAN = re.compile(r"IT\d{2}[A-Z]\d{10}[0-9A-Z]{12}")
# soldi che tornano dal fornitore: solo con una di queste parole nella causale. Per nome soltanto le entrate prendevano
# le caparre dei clienti ('MARCO …' → Hotel Marconi), gli accrediti POS (NEXI → NEXIS) e i riaddebiti tra società
RE_RIMBORSO = re.compile(r"\b(RESO|RESA|RIMBORS\w*|STORN\w*|RESTITU\w*|NOT[AE]\s+(?:DI\s+)?CREDITO|"
                         r"(?:ACCREDITO|BONIFICO|PAGAMENTO|ADDEBITO)\s+ERRAT\w*|DOPPI\w*\s+PAGAMENT\w*)\b")
GIORNI_SENZA_BANCA = 40     # fattura "presunta pagata" (carta, contanti) se il fornitore non ha pagamenti così vicini

# acquisti su Amazon da venditori esterni: addebiti di Amazon Payments ("AMZN Mktp"), fatture dei venditori (estere =
# integrazioni dello studio). Il nome in banca non è il fornitore: mai per nome, solo per importo e data
RE_MARKETPLACE = re.compile(r"AMAZON\s+PAYMENTS|AMZN\s+MKTP", re.IGNORECASE)
GIORNI_MARKETPLACE = (-3, 10)        # addebito da 3 giorni prima a 10 dopo la fattura (originale, per le estere)
GIORNI_PROPOSTA_MARKETPLACE = 60     # fatture di pari importo proposte per gli addebiti non abbinati
RE_ORDINE_AMAZON = r"\d{3}-\d{7}-\d{7}"   # numero d'ordine Amazon (es. 408-1305879-5607501) nell'XML della fattura
# numero d'ordine d'acquisto scritto dall'utente in Amazon Business ('11-26' = 11° ordine del 2026, foglio degli ordini):
# Amazon lo riporta nella causale SEPA e il venditore nell'XML (<IdDocumento> di DatiOrdineAcquisto)
RE_ORDINE_SDD = re.compile(r"SEPA\s+(\d{1,3}-\d{2})\s")
RE_ORDINE_XML = r"<IdDocumento>\s*(\d{1,3}-\d{2})\s*</IdDocumento>"

NOMI_ABI = {"26//11": "Bonifico", "26//10": "Bonifico", "26//31": "Bonifico", "31//48": "Ri.Ba.",
            "31//22": "Addebito SEPA", "31//21": "Addebito SEPA", "13//00": "Assegno"}
REGOLE = {"manuale": "scelto a mano", "abbinamento": "abbinato alla scadenza", "iban": "IBAN delle fatture",
          "alias": "nome imparato", "nome": "nome", "nome_debole": "nome simile",
          "marketplace": "Amazon: fattura del venditore di pari importo",
          "marketplace_ordine": "Amazon: numero d'ordine nella fattura",
          # spese degli estratti delle carte (v4.47.0)
          "carta_manuale": "carta: scelto a mano", "carta_nome": "carta: nome imparato",
          "carta_importo": "carta: fattura di pari importo", "carta_nome_fornitore": "carta: nome del fornitore"}


@dataclass
class Fornitore:
    piva: str
    nome: str
    codici: set = field(default_factory=set)        # codici Passcom (conto dello studio)
    alias: set = field(default_factory=set)         # nomi in banca imparati (normalizzati)
    iban: set = field(default_factory=set)


@dataclass
class Riga:
    chiave: str                 # chiave della nota manuale
    data: date
    tipo: str                   # fattura | nota_credito | non_dovuto | banca | entrata | manuale | carta | contanti
                                # | scontrino | chiusura | apertura
    descrizione: str
    dare: Decimal = ZERO
    avere: Decimal = ZERO
    note: list = field(default_factory=list)
    fattura_id: Optional[int] = None
    movimento_id: Optional[int] = None
    regola: Optional[str] = None
    prima_apertura: bool = False    # prima della data di apertura degli estratti: solo da consultare


def iban_nel_testo(testo: Optional[str]) -> list:
    return RE_IBAN.findall((testo or "").replace(" ", "").upper())


def causale_breve(testo: Optional[str], limite: int = 90) -> str:
    """Causale leggibile di un movimento: senza prefissi della banca, identificativi e "Info aggiuntive"."""
    t = re.sub(r"\s+", " ", testo or "").strip()
    t = re.split(r"ID\.BON:|Info aggiuntive|Codice Riferimento", t)[0]
    t = re.sub(r"^(Bonifico tramite Internet Banking|SDD Core - Richiesta Incasso SEPA|Addebito RIBA CBI attivo)\s*\*?",
               "", t).strip(" *-")
    return t[:limite].strip()


def _chiave_parola(p: str) -> str:
    return p[:4]


def assegna_movimenti(fornitori: list, movimenti: list, manuali: dict, da_abbinamenti: dict,
                      solo_certi: set = frozenset()) -> tuple:
    """(assegnati {movimento_id: (piva, regola)}, ambigui {movimento_id: [piva, ...]}).
    `movimenti`: oggetti con id, controparte, testo, causale_abi. `manuali`: {movimento_id: piva o None (nessuno)}.
    `da_abbinamenti`: {movimento_id: piva} dagli abbinamenti automatici/confermati con le scadenze.
    `solo_certi`: movimenti (restituzioni ai clienti) che vanno a un fornitore solo con scelta a mano, abbinamento,
    IBAN o nome imparato, mai per somiglianza del nome."""
    per_iban = defaultdict(set)
    per_alias = defaultdict(set)
    indice = defaultdict(set)                       # prime 4 lettere di una parola del nome → fornitori
    for f in fornitori:
        for i in f.iban:
            per_iban[i].add(f.piva)
        for a in f.alias:
            per_alias[a].add(f.piva)
        for p in parole(f.nome):
            if len(p) >= 3:
                indice[_chiave_parola(p)].add(f.piva)
    per_piva = {f.piva: f for f in fornitori}

    assegnati, ambigui = {}, {}
    for m in movimenti:
        if m.id in manuali:
            if manuali[m.id] in per_piva:
                assegnati[m.id] = (manuali[m.id], "manuale")
            continue
        if m.id in da_abbinamenti and da_abbinamenti[m.id] in per_piva:
            assegnati[m.id] = (da_abbinamenti[m.id], "abbinamento")
            continue
        if e_marketplace(m):                        # 'AMAZON PAYMENTS EUROPE' andava a DM EUROPE per nome
            continue
        if NOMI_ABI.get(m.causale_abi) == "Bonifico":
            da_iban = set().union(*(per_iban.get(i, set()) for i in iban_nel_testo(m.testo)))
            if len(da_iban) == 1:
                assegnati[m.id] = (next(iter(da_iban)), "iban")
                continue
        nome = normalizza_nome(m.controparte)
        if nome and len(per_alias.get(nome, ())) == 1:
            assegnati[m.id] = (next(iter(per_alias[nome])), "alias")
            continue
        if m.id in solo_certi:
            continue
        candidati = set()
        for p in parole(m.controparte):
            candidati |= indice.get(_chiave_parola(p), set())
        pc = set(parole(m.controparte))
        # a parità di forza vince chi ha più parole identiche: 'Hotel Du Parc Snc' è HOTEL DU PARC SNC, non
        # HOTELPERFORMANCE (troncamento 'HOTEL') né 'Hotel and Meeting Center' (una parola sola)
        forze = {piva: (forza_nome(per_piva[piva].nome, m.controparte), len(pc & set(parole(per_piva[piva].nome))))
                 for piva in candidati}
        migliore = max(forze.values(), default=(0, 0))
        if migliore[0] == 0:
            continue
        vincitori = [p for p, v in forze.items() if v == migliore]
        if len(vincitori) == 1:
            assegnati[m.id] = (vincitori[0], "nome" if migliore[0] == 2 else "nome_debole")
        else:
            ambigui[m.id] = sorted(vincitori)
    return assegnati, ambigui


def e_marketplace(m) -> bool:
    """Addebito di un acquisto su Amazon da un venditore esterno (pagato ad Amazon Payments, non al fornitore)."""
    return bool(RE_MARKETPLACE.search(f"{m.controparte or ''} {m.testo or ''}"))


def ordine_nel_movimento(testo: Optional[str]) -> Optional[str]:
    """Numero d'ordine d'acquisto scritto in Amazon Business (es. '11-26') nella causale dell'addebito SEPA."""
    x = RE_ORDINE_SDD.search(testo or "")
    return x.group(1) if x else None


def assegna_marketplace(movimenti: list, candidate: list, ordini: Optional[dict] = None) -> tuple:
    """(assegnati {movimento_id: (piva, regola)}, liberi {movimento_id: [FatturaCandidata, ...]}).
    1) `marketplace_ordine`: il numero d'ordine dell'addebito ('11-26') è nell'XML della fattura (`ordini`:
       {impronta: {numeri}}), con lo stesso importo e la data entro GIORNI_PROPOSTA_MARKETPLACE;
    2) `marketplace`: una sola fattura (o più dello stesso venditore: la più vicina) di pari importo con la data in
       GIORNI_MARKETPLACE — le integrazioni estere non hanno il numero d'ordine.
    Ogni fattura paga un addebito solo. `liberi`: addebiti non assegnati con le fatture di pari importo entro
    GIORNI_PROPOSTA_MARKETPLACE, dalla più vicina. `candidate`: FatturaCandidata (impronta, piva, nome, data, importi)."""
    ordini = ordini or {}
    da, a = GIORNI_MARKETPLACE
    usate, assegnati, liberi = set(), {}, {}
    in_ordine = sorted(movimenti, key=lambda m: (m.data, m.id))

    def scegli(m, trovate, regola):
        trovate = sorted(trovate, key=lambda c: abs((m.data - c.data).days))
        if trovate and len({c.piva for c in trovate}) == 1:
            usate.add(trovate[0].impronta)
            assegnati[m.id] = (trovate[0].piva, regola)

    for m in in_ordine:
        numero = ordine_nel_movimento(m.testo)
        if numero:
            scegli(m, [c for c in candidate if c.impronta not in usate and numero in ordini.get(c.impronta, ())
                       and -m.importo in c.importi
                       and abs((m.data - c.data).days) <= GIORNI_PROPOSTA_MARKETPLACE], "marketplace_ordine")
    for m in in_ordine:
        if m.id not in assegnati:
            scegli(m, [c for c in candidate if c.impronta not in usate and -m.importo in c.importi
                       and da <= (m.data - c.data).days <= a], "marketplace")
    for m in movimenti:
        if m.id not in assegnati:
            valore = -m.importo
            liberi[m.id] = sorted((c for c in candidate if c.impronta not in usate and valore in c.importi
                                   and abs((m.data - c.data).days) <= GIORNI_PROPOSTA_MARKETPLACE),
                                  key=lambda c: abs((m.data - c.data).days))
    return assegnati, liberi


def possibili_pagamenti(fornitore: Fornitore, movimenti: list, assegnati: dict, ambigui: dict, manuali: dict) -> list:
    """Pagamenti senza fornitore con la prima parola del nome in comune (anche corta, es. 'A2A SPA' per 'A2A Energia
    SpA'), raggruppati per nome in banca: [{nome, controparte, movimenti}]. Confermando il nome, HotelOS lo impara e
    collega tutti i pagamenti con quel nome."""
    # solo la prima parola del nome: 'Sky Italia' con 'ITALIA' prendeva anche American Express Italia
    mie = {p for p in parole(fornitore.nome) if len(p) >= 3}
    mie = {next(p for p in parole(fornitore.nome) if p in mie)} if mie else set()
    gruppi = {}
    for m in movimenti:
        if m.id in assegnati or m.id in ambigui or m.id in manuali or not m.controparte:
            continue
        pc = set(parole(m.controparte))
        if not any(a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))
                   for a in mie for b in pc):
            continue
        nome = normalizza_nome(m.controparte)
        gruppi.setdefault(nome, {"nome": nome, "controparte": m.controparte, "movimenti": []})["movimenti"].append(m)
    return sorted(gruppi.values(), key=lambda g: -len(g["movimenti"]))


def righe_fattura(f, da_pagare: Decimal, omaggio: bool) -> list:
    """Righe di una fattura: Avere il totale (Dare per le note di credito, l'imponibile per le integrazioni estere),
    più una riga in Dare per la parte che non si paga al fornitore (ritenuta, omaggio, importo scalato)."""
    chiave = f"F:{f.impronta}"
    numero = f"n. {f.numero} del {f.data_documento.strftime('%d/%m/%Y')}"
    if f.autofattura:
        if f.tipo_documento not in TIPI_INTEGRAZIONE:
            return []
        imponibile = f.imponibile if f.imponibile is not None else f.totale
        return [Riga(chiave, f.data_documento, "fattura",
                     f"Fattura estera {numero} (integrazione {f.tipo_documento}: al fornitore si paga l'imponibile)",
                     avere=imponibile, fattura_id=f.id)]
    if f.nota_credito or f.totale < 0:
        # anche fatture (TD01) con importo negativo: Caffè Pascucci storna così una fattura sbagliata
        testo = f"Nota di credito {numero}" + ("" if f.nota_credito else " (emessa come fattura con importo negativo)")
        return [Riga(chiave, f.data_documento, "nota_credito", testo, dare=abs(f.totale), fattura_id=f.id)]
    out = [Riga(chiave, f.data_documento, "fattura", f"Fattura {numero}", avere=f.totale, fattura_id=f.id)]
    dovuto = ZERO if omaggio else da_pagare
    differenza = f.totale - dovuto
    if differenza > TOLLERANZA:
        if omaggio:
            testo = "Omaggio senza rivalsa IVA: nulla è dovuto al fornitore"
        elif f.ritenuta and abs(differenza - f.ritenuta) <= TOLLERANZA:
            testo = "Ritenuta d'acconto (si versa con l'F24, non al fornitore)"
        else:
            testo = f"Non da pagare secondo la fattura (da pagare {formatta_euro_it(dovuto)})"
        out.append(Riga(f"{chiave}:nd", f.data_documento, "non_dovuto", testo, dare=differenza, fattura_id=f.id))
    return out


def riga_movimento(m, regola: str) -> Riga:
    tipo = NOMI_ABI.get(m.causale_abi, "Pagamento")
    riga = Riga(f"M:{m.id}", m.data, "banca", f"{tipo} del {m.data.strftime('%d/%m/%Y')} – {causale_breve(m.testo)}",
                dare=-m.importo, movimento_id=m.id, regola=regola)
    if regola == "nome_debole":
        riga.note.append("Collegato al fornitore solo per somiglianza del nome: da verificare")
    return riga


def e_rimborso(testo: Optional[str]) -> bool:
    """Entrata in banca che è un rimborso del fornitore (reso, storno, accredito errato, nota di credito)."""
    return bool(RE_RIMBORSO.search((testo or "").upper()))


def riga_entrata(m, regola: str) -> Riga:
    """Soldi ricevuti dal fornitore (rimborso): in Avere, riducono quanto gli è stato pagato."""
    return Riga(f"M:{m.id}", m.data, "entrata",
                f"Rimborso ricevuto il {m.data.strftime('%d/%m/%Y')} – {causale_breve(m.testo)}",
                avere=m.importo, movimento_id=m.id, regola=regola)


def contanti_presunti(f, dovuto: Decimal, rate: list, chiusa_in_passcom: bool, gia_pagata: bool,
                      pagamenti_vicini: bool) -> Optional[Riga]:
    """Fattura da pagare in contanti (MP01 in tutte le rate), chiusa dallo studio in Passcom, senza uscita di Cassa né
    pagamento a mano collegati e senza pagamenti in banca del fornitore entro 40 giorni: pagata in contanti, presunto
    (es. Benelli 2025, prima che la Cassa registrasse le uscite). Non basta la modalità da sola: Ortofrutta ne ha 43
    con MP01 e le paga in banca."""
    if not rate or dovuto <= 0 or not chiusa_in_passcom or gia_pagata or pagamenti_vicini:
        return None
    if any(r.tipo_pagamento != "CONTANTI" for r in rate):
        return None
    return Riga(f"Q:{f.impronta}", f.data_documento, "contanti",
                "Pagata in contanti (presunto: fattura con pagamento in contanti, chiusa in Passcom, nessuna uscita "
                "collegata in Cassa)", dare=dovuto, fattura_id=f.id)


def aggiungi_chiusure(righe: list, anni_chiusi: set) -> None:
    """Per ogni anno scelto "chiusura dell'anno precedente" aggiunge al 31/12 dell'anno prima una riga che porta il
    saldo a zero: l'anno riparte da zero (vecchie fatture pagate senza traccia nei dati, saldi già verificati)."""
    for anno in sorted(anni_chiusi):
        saldo = sum((r.avere - r.dare for r in righe if r.data.year < anno), ZERO)
        if abs(saldo) <= TOLLERANZA:
            continue
        righe.append(Riga(f"Z:{anno}", date(anno - 1, 12, 31), "chiusura",
                          f"Saldo al 31/12/{anno - 1} considerato chiuso (scelta a mano)",
                          dare=saldo if saldo > 0 else ZERO, avere=-saldo if saldo < 0 else ZERO))


TIPI_PAGAMENTO = ("banca", "manuale", "contanti", "carta")
PREFISSO_SCONTRINO = "SC:"      # riga scontrino = "SC:" + chiave del pagamento che documenta ("SC:S:12", "SC:C:7")


def riga_scontrino(pagamento: Riga) -> Riga:
    """Documento di un pagamento senza fattura elettronica (scontrino di farmacia, supermercato, piccolo negozio): riga
    in Avere di pari importo, così il pagamento non resta un credito verso il fornitore."""
    return Riga(PREFISSO_SCONTRINO + pagamento.chiave, pagamento.data, "scontrino",
                f"Scontrino del {pagamento.data.strftime('%d/%m/%Y')} (nessuna fattura elettronica)",
                avere=pagamento.dare, dare=pagamento.avere)




def _numero(descrizione: str) -> Optional[str]:
    """Numero della fattura nella descrizione della riga ('Fattura n. 4/1 del …' → '4/1')."""
    m = re.search(r"n\. (.+?) del \d", descrizione)
    return m.group(1).strip().upper() if m else None


def _re_numero(descrizione: str):
    """Regex che riconosce il numero della fattura citato in una causale ('FT 4/1', 'fattura n. 4-1'), o None se il
    numero è troppo corto per non confondersi (almeno 3 caratteri, separatori compresi)."""
    numero = _numero(descrizione)
    return _regex_numero(numero) if numero else None


@lru_cache(maxsize=10_000)
def _regex_numero(numero: str):
    """Numero corto ('4/1', '112'): solo dopo 'FT'/'FATT'. Numero lungo e distintivo (≥ 6 caratteri con cifre, es.
    'INR1571868'): anche da solo, come negli addebiti SDD di ALD ('SDD INR1571868') che non scrivono 'FT'.
    Con il sezionale ('3/1321') vale anche il solo progressivo dopo 'FT'/'FATT' ('Saldo Ft 1321')."""
    if len(numero) < 3:
        return None
    parti = [re.escape(p) for p in re.split(r"[/\-\s]+", numero) if p]
    corpo = r"\s*[/\-]\s*".join(parti)
    prefisso = r"(?:FT|FATT\w*)\.?\s*(?:N\.?\s*)?"
    if len("".join(parti)) >= 6 and any(c.isdigit() for c in numero):
        intero = r"(?<![\w/])(?:" + prefisso + r")?" + corpo + r"(?![\w/])"
    else:
        intero = r"\b" + prefisso + corpo + r"(?![\w/])"
    # sezionale davanti al progressivo ('3/1321'): la causale cita spesso il solo progressivo, 'Saldo Ft 1321'
    # (HOTELPERFORMANCE, v4.56.1); il progressivo da solo vale solo dopo 'FT'/'FATT'
    sezionale = re.fullmatch(r"(\d{1,2})\s*/\s*(\d{3,})", numero)
    if sezionale:
        intero += r"|\b" + prefisso + re.escape(sezionale.group(2)) + r"(?![\w/])"
    return re.compile(intero)


def _dovuti(righe: list) -> dict:
    """{fattura_id: da pagare} = Avere della fattura − righe "non dovuto" della stessa fattura (una passata sola)."""
    non_dovuto = defaultdict(lambda: ZERO)
    for r in righe:
        if r.tipo == "non_dovuto":
            non_dovuto[r.fattura_id] += r.dare
    return {r.fattura_id: r.avere - non_dovuto[r.fattura_id] for r in righe if r.tipo == "fattura"}


def fatture_pagate_dopo(righe: list, apertura: date, stornate: Optional[set] = None) -> list:
    """Fatture prima dell'apertura pagate dopo (es. dicembre 2025 pagata a gennaio 2026): un pagamento dopo l'apertura
    di pari importo, entro 180 gg dalla fattura, che non è di una fattura di pari importo dopo l'apertura. Ogni
    pagamento conta una volta sola. Le Ri.Ba. che pagano più fatture insieme non si riconoscono (MARR)."""
    dovuti = _dovuti(righe)
    prima = [r for r in righe if r.tipo == "fattura" and r.data < apertura]
    dopo = [r for r in righe if r.tipo == "fattura" and r.data >= apertura]
    usate, out, pagamenti_usati = set(), [], set()
    # anche le note di credito dopo l'apertura chiudono fatture di prima (fattura sbagliata di dicembre stornata a
    # gennaio): finiscono in `stornate` (fattura_id) per la descrizione
    con_scontrino = {r.chiave[len(PREFISSO_SCONTRINO):] for r in righe if r.tipo == "scontrino"}
    pagamenti = sorted((r for r in righe if (r.tipo in TIPI_PAGAMENTO or r.tipo == "nota_credito")
                        and r.data >= apertura and r.chiave not in con_scontrino), key=lambda r: r.data)
    # rate che citano il numero della fattura ('saldo ft 4/1', 'FT 4-1'): affitto Du Parc 2025 pagato in 5 bonifici;
    # numeri lunghi anche senza 'FT' ('SDD INR1571868' di ALD, che fattura ogni mese lo stesso importo)
    citanti = [(p, p.descrizione.upper()) for p in pagamenti]
    # la numerazione riparte ogni anno: 'saldo FT 112' di aprile 2026 è della ft 112 del 2026 (NEST), non di quella
    # del 2025 con lo stesso numero. Vale la fattura dopo l'apertura con quel numero già emessa al giorno del pagamento
    numeri_dopo = defaultdict(list)
    for g in dopo:
        numeri_dopo[_numero(g.descrizione)].append(g.data)
    for f in sorted(prima, key=lambda f: f.data) if citanti else []:
        cita = _re_numero(f.descrizione)
        if cita is None:
            continue
        piu_recenti = numeri_dopo.get(_numero(f.descrizione), [])
        mie = [p for p, testo in citanti if p.chiave not in pagamenti_usati and cita.search(testo)
               and not any(d <= p.data for d in piu_recenti)]
        if mie:
            pagato = min(sum((p.dare for p in mie), ZERO), dovuti[f.fattura_id])
            pagamenti_usati.update(p.chiave for p in mie)
            usate.add(f.fattura_id)
            out.append((f, pagato))
    for pag in pagamenti:
        if pag.chiave in pagamenti_usati:
            continue
        if any(abs(dovuti[f.fattura_id] - pag.dare) <= TOLLERANZA and abs((pag.data - f.data).days)
               <= GIORNI_FATTURA_PAGAMENTO for f in dopo):
            continue
        for f in sorted(prima, key=lambda f: f.data):
            if f.fattura_id not in usate and abs(dovuti[f.fattura_id] - pag.dare) <= TOLLERANZA \
                    and 0 <= (pag.data - f.data).days <= GIORNI_FATTURA_PAGAMENTO:
                usate.add(f.fattura_id)
                out.append((f, dovuti[f.fattura_id]))
                if pag.tipo == "nota_credito" and stornate is not None:
                    stornate.add(f.fattura_id)
                break
    return out


def aggiungi_apertura(righe: list, apertura: date, aperte_passcom: list) -> None:
    """Gli estratti partono dalla data di apertura: quel che viene prima resta da consultare (`prima_apertura`, senza
    note automatiche) ma non conta. Riga al giorno prima che azzera il saldo ricostruito, poi il **saldo di apertura**:
    scadenze ancora aperte in Passcom con documento prima dell'apertura (`aperte_passcom`: [(numero, importo)]) + fatture
    prima dell'apertura pagate dopo (`fatture_pagate_dopo`)."""
    stornate = set()
    pagate = fatture_pagate_dopo(righe, apertura, stornate)
    saldo_prima = ZERO
    for r in righe:
        if r.data < apertura:
            r.prima_apertura = True
            r.note = []
            saldo_prima += r.avere - r.dare
    vigilia = apertura - timedelta(days=1)
    if abs(saldo_prima) > TOLLERANZA:
        righe.append(Riga(f"Z:{apertura.isoformat()}", vigilia, "chiusura",
                          f"Saldo ricostruito non considerato: gli estratti partono dal {apertura.strftime('%d/%m/%Y')}",
                          dare=saldo_prima if saldo_prima > 0 else ZERO, avere=-saldo_prima if saldo_prima < 0 else ZERO,
                          prima_apertura=True))
    voci = [f"ft {n or '—'} aperta in Passcom ({formatta_euro_it(i)})" for n, i in aperte_passcom] + \
           [f"{f.descrizione.replace('Fattura ', 'ft ')} "
            f"{'stornata dopo con nota di credito' if f.fattura_id in stornate else 'pagata dopo'} ({formatta_euro_it(d)})"
            for f, d in pagate]
    importo = sum((i for _, i in aperte_passcom), ZERO) + sum((d for _, d in pagate), ZERO)
    if abs(importo) > TOLLERANZA:
        righe.append(Riga(f"A:{apertura.isoformat()}", apertura, "apertura",
                          f"Saldo di apertura al {apertura.strftime('%d/%m/%Y')}: " + "; ".join(voci),
                          dare=-importo if importo < 0 else ZERO, avere=importo if importo > 0 else ZERO))


def nota_pagamento_senza_fattura(righe: list) -> None:
    """Pagamenti in banca senza una fattura di pari importo (totale o da pagare) nei 180 giorni prima né dopo: acconti,
    proforma o più fatture pagate insieme. Esclusi quelli già abbinati a una scadenza e le Ri.Ba. (pagano di regola
    tutte le fatture di un mese insieme: MARR)."""
    dovuti = _dovuti(righe)
    importi = [(r.data, dovuti[r.fattura_id], r.avere) for r in righe if r.tipo == "fattura"]
    for r in righe:
        if r.tipo != "banca" or r.regola in ("abbinamento", "manuale") or r.descrizione.startswith("Ri.Ba."):
            continue
        vicine = [(d, dov, tot) for d, dov, tot in importi if abs((r.data - d).days) <= GIORNI_FATTURA_PAGAMENTO]
        if not any(abs(r.dare - dov) <= TOLLERANZA or abs(r.dare - tot) <= TOLLERANZA for _, dov, tot in vicine):
            r.note.append("Nessuna fattura di pari importo: acconto, proforma o più fatture pagate insieme?")


ORDINE_TIPO = {"apertura": -1, "fattura": 0, "scontrino": 0, "nota_credito": 1, "non_dovuto": 2, "carta": 3, "manuale": 4, "contanti": 5, "banca": 6,
               "entrata": 7, "chiusura": 8}


def estratto(righe: list, anni: list) -> dict:
    """Saldo progressivo per gli anni scelti: per ogni anno saldo iniziale (tutto ciò che viene prima), righe, totali e
    saldo finale. Anche anni non consecutivi: ognuno riparte dal saldo calcolato su tutti i precedenti."""
    ordinate = sorted(righe, key=lambda r: (r.data, ORDINE_TIPO.get(r.tipo, 9), r.chiave))
    blocchi = []
    for anno in sorted(set(anni)):
        saldo = sum((r.avere - r.dare for r in ordinate if r.data.year < anno), ZERO)
        iniziale, dare, avere, out = saldo, ZERO, ZERO, []
        for r in ordinate:
            if r.data.year != anno:
                continue
            saldo += r.avere - r.dare
            dare += r.dare
            avere += r.avere
            out.append((r, saldo))
        blocchi.append({"anno": anno, "saldo_iniziale": iniziale, "dare": dare, "avere": avere, "saldo_finale": saldo,
                        "righe": out})
    return {"anni": blocchi, "saldo": sum((r.avere - r.dare for r in ordinate), ZERO),
            "anni_disponibili": sorted({r.data.year for r in ordinate})}


# ── Modalità Check: righe che si pareggiano ────────────────────────────────────────────────────────────────────────
GIORNI_CHECK = 180           # pagamento cercato fino a 180 gg dopo la fattura (e fino a 10 prima: proforma, anticipi)
GIORNI_CHECK_PRIMA = 10
MAX_COMBINAZIONE = 4         # una Ri.Ba./un bonifico paga al massimo 4 fatture insieme (o una fattura in 4 rate)
MAX_CANDIDATI = 10           # combinazioni cercate tra le 10 righe più vicine: oltre, troppe somme uguali per caso
REGOLE_CHECK = {"collegato": "collegamento certo", "numero": "numero della fattura nella causale",
                "importo": "stesso importo", "somma": "somma di più righe", "manuale": "barrata a mano"}


def pareggi(righe: list, certi: dict) -> dict:
    """{chiave riga: (gruppo, regola)} per le righe dall'apertura che si annullano tra loro (somma Avere = somma Dare):
    fatture (al netto di ritenute/omaggi/non dovuto, che si barrano con la loro fattura) e saldo di apertura da una
    parte, pagamenti e note di credito dall'altra (rimborsi e storni in Avere come le fatture). In ordine:
    1) `collegato`: `certi` {chiave pagamento: {fattura_id o chiave di un'altra riga}} (abbinamento, carta, contanti,
       pagata a mano, scontrino);
    2) `numero`: pagamenti che citano il numero della fattura ('saldo FT 240', anche a rate);
    3) `importo`: stesso importo, dal più vicino nel tempo; 4) `somma`: più fatture in un pagamento o più pagamenti
    per una fattura, fino a MAX_COMBINAZIONE, scegliendo le righe più vecchie.
    Le righe prima dell'apertura e quelle di chiusura/apertura vuote non entrano. Solo calcolo, nessun salvataggio."""
    from itertools import combinations

    attive = [r for r in righe if not r.prima_apertura and r.tipo not in ("chiusura",) and (r.dare or r.avere)]
    nd = defaultdict(list)                                  # fattura_id → righe "non dovuto" (in Dare)
    for r in attive:
        if r.tipo == "non_dovuto" and r.fattura_id:
            nd[r.fattura_id].append(r)
    # voci da pareggiare: (chiavi, importo con segno, data, riga principale); + = da pagare, − = pagato
    voci, per_fattura = [], {}
    for r in attive:
        if r.tipo == "non_dovuto" and r.fattura_id in {x.fattura_id for x in attive if x.tipo == "fattura"}:
            continue
        chiavi = [r.chiave] + ([x.chiave for x in nd[r.fattura_id]] if r.tipo == "fattura" else [])
        valore = r.avere - r.dare - (sum((x.dare for x in nd[r.fattura_id]), ZERO) if r.tipo == "fattura" else ZERO)
        if abs(valore) <= TOLLERANZA:                       # fattura tutta non dovuta (omaggio): già a zero
            voci.append({"chiavi": chiavi, "valore": ZERO, "data": r.data, "riga": r, "zero": True})
            continue
        v = {"chiavi": chiavi, "valore": valore, "data": r.data, "riga": r}
        voci.append(v)
        if r.tipo == "fattura" and r.fattura_id:
            per_fattura[r.fattura_id] = v
    out, gruppo = {}, [0]

    def libera(v):
        return v["chiavi"][0] not in out

    def chiudi(gruppo_voci, regola):
        if any(not libera(v) for v in gruppo_voci):
            return False
        if abs(sum((v["valore"] for v in gruppo_voci), ZERO)) > TOLLERANZA:
            return False
        gruppo[0] += 1
        for v in gruppo_voci:
            for c in v["chiavi"]:
                out[c] = (gruppo[0], regola)
        return True

    for v in voci:
        if v.get("zero"):
            gruppo[0] += 1
            for c in v["chiavi"]:
                out[c] = (gruppo[0], "importo")
    per_chiave = {v["chiavi"][0]: v for v in voci}
    # 1) collegamenti certi: pagamenti collegati alle stesse fatture formano un gruppo
    legami = defaultdict(set)
    def documento(f):
        return per_fattura.get(f) if isinstance(f, int) else per_chiave.get(f)

    for chiave, fatture in certi.items():
        if chiave in per_chiave:
            legami[frozenset(f for f in fatture if documento(f) is not None)].add(chiave)
    for fatture, pagamenti in legami.items():
        if fatture:
            chiudi([documento(f) for f in fatture] + [per_chiave[p] for p in pagamenti], "collegato")
    # 2) numero della fattura citato nella causale (anche rate)
    pagamenti = [v for v in voci if v["valore"] < 0]
    for f in sorted((v for v in voci if v["riga"].tipo == "fattura" and v["valore"] > 0), key=lambda v: v["data"]):
        if not libera(f):
            continue
        cita = _re_numero(f["riga"].descrizione)
        if cita is None:
            continue
        mie = [p for p in pagamenti if libera(p) and cita.search(p["riga"].descrizione.upper()) and p["data"] >= f["data"] - timedelta(GIORNI_CHECK_PRIMA)]
        if mie:
            chiudi([f] + mie, "numero")

    def vicini(v, altri):
        da, a = v["data"] - timedelta(GIORNI_CHECK), v["data"] + timedelta(GIORNI_CHECK)
        return sorted((x for x in altri if libera(x) and da <= x["data"] <= a),
                      key=lambda x: abs((x["data"] - v["data"]).days))[:MAX_CANDIDATI]

    # 3) stesso importo: da pagare ↔ pagato, il più vicino nel tempo (pagamento di preferenza dopo la fattura)
    debiti = sorted((v for v in voci if v["valore"] > 0), key=lambda v: v["data"])
    crediti = [v for v in voci if v["valore"] < 0]
    for d in debiti:
        if not libera(d):
            continue
        uguali = [c for c in vicini(d, crediti) if abs(c["valore"] + d["valore"]) <= TOLLERANZA
                  and c["data"] >= d["data"] - timedelta(GIORNI_CHECK_PRIMA)]
        if uguali:
            uguali.sort(key=lambda c: (c["data"] < d["data"], abs((c["data"] - d["data"]).days)))
            chiudi([d, uguali[0]], "importo")
    # 4) somme: un pagamento per più fatture (Ri.Ba. di fine mese), più pagamenti per una fattura (rate)
    for singola, molte in ((crediti, debiti), (debiti, crediti)):
        for s in sorted(singola, key=lambda v: v["data"]):
            if not libera(s):
                continue
            cand = vicini(s, molte)
            trovata = None
            for n in range(2, MAX_COMBINAZIONE + 1):
                for combo in combinations(cand, n):
                    if abs(sum((c["valore"] for c in combo), s["valore"])) <= TOLLERANZA:
                        chiave = sum(c["data"].toordinal() for c in combo)
                        if trovata is None or chiave < trovata[0]:
                            trovata = (chiave, combo)
                if trovata:
                    break
            if trovata:
                chiudi([s, *trovata[1]], "somma")
    return out
