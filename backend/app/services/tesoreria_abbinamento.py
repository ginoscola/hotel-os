"""Motore di abbinamento scadenze Passcom ↔ movimenti bancari (modulo Tesoreria, Fase 2). Funzioni pure.

Una scadenza aperta per lo studio è "pagata" se in banca c'è un'uscita compatibile. La modalità indicata
in Passcom è solo un'indicazione (decisione dell'utente, 29/10/2026): si cerca prima con la regola della
modalità indicata, poi con gli altri canali (il risultato è allora sempre da confermare).

Canali (codice causale ABI dell'estratto conto):
- **Ri.Ba.** (`31//48`, "Ri.Ba. scadenza gg/mm/aa"): scadenze RIC.BANC. dello stesso fornitore e della
  stessa data, entro ±3 giorni. Una Ri.Ba. può pagare più fatture e un fornitore può avere più addebiti lo
  stesso giorno (MARR): si confronta la **somma** delle scadenze con la somma degli addebiti, poi 1:1.
- **Addebito diretto SDD** (`31//22`, `31//21`): stesso importo, creditore simile, ±7 giorni.
- **Bonifico** (`26//11`, `26//10`, `26//31`): stesso importo o somma delle fatture citate nella causale
  ("saldo ft 1762 1763"), nome simile, ±15 giorni. Oltre, solo se coincidono importo, nome e numero della
  fattura citato in causale: sempre da confermare.
- **Assegno** (`13//00`): la banca non riporta il beneficiario → solo importo e data, sempre da confermare.

Stati: `automatico` solo se sicuro (nome riconosciuto con forza piena, importo esatto, modalità indicata,
un solo candidato); altrimenti `proposto` (da confermare). Gli abbinamenti già confermati/scartati e le
scadenze segnate pagate a mano non si toccano: arrivano qui come esclusioni.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from typing import Optional

CENT = Decimal("0.01")

ABI_RIBA = ("31//48",)
ABI_SDD = ("31//22", "31//21")
ABI_BONIFICO = ("26//11", "26//10", "26//31")
ABI_ASSEGNO = ("13//00",)
ABI_PAGAMENTI = ABI_RIBA + ABI_SDD + ABI_BONIFICO + ABI_ASSEGNO

# Modalità Passcom → canale principale
CANALE_DI_MODALITA = {"RIC.BANC.": "riba", "ADDEB. C/C": "sdd", "BONIFICO": "bonifico", "RIMESSA": "bonifico"}

FINESTRA = {"riba": 3, "sdd": 7, "bonifico": 15}
FINESTRA_ALTRO = (-30, 45)          # altra modalità: da 30 giorni prima a 45 dopo la scadenza
DATA_NEL_TESTO = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")     # non è un numero di fattura
MAX_COMBINAZIONI = 6                # addebiti Ri.Ba. dello stesso giorno provati insieme

# Parole che non distinguono un fornitore (forme societarie, articoli)
PAROLE_VUOTE = {
    "SPA", "SRL", "SRLS", "SNC", "SAS", "SS", "STP", "SOC", "SOCIETA", "COOP", "COOPERATIVA", "PER", "AZIONI",
    "DI", "DEL", "DELLA", "DELLE", "DEI", "E", "ED", "IL", "LA", "LE", "LO", "GLI", "C", "CO", "A", "UNICO",
    "SOCIO", "RESPONSABILITA", "LIMITATA", "BENEFIT", "LTD", "LIMITED", "LLC", "INC", "BV", "GMBH", "SLU", "SL",
    "SA", "AG", "UNIPERSONALE", "VIA", "DEP",
}


@dataclass
class ScadenzaDaAbbinare:
    chiave: str
    data_scadenza: date
    tipo_pagamento: str
    codice_fornitore: str
    fornitore: str
    importo: Decimal
    numero_documento: Optional[str] = None
    data_documento: Optional[date] = None


@dataclass
class MovimentoUscita:
    id: int
    data: date
    importo: Decimal                    # negativo
    causale_abi: Optional[str]
    controparte: Optional[str]
    testo: str                          # causale + descrizione

    @property
    def canale(self) -> Optional[str]:
        abi = self.causale_abi or ""
        if abi in ABI_RIBA:
            return "riba"
        if abi in ABI_SDD:
            return "sdd"
        if abi in ABI_BONIFICO:
            return "bonifico"
        if abi in ABI_ASSEGNO:
            return "assegno"
        return None


@dataclass
class Proposta:
    chiavi: list
    movimenti: list                     # id movimento
    stato: str                          # automatico | proposto
    regola: str                         # riba, riba_somma, sdd, bonifico, bonifico_somma, assegno, altra_modalita
    nota: str = ""
    nomi_banca: list = field(default_factory=list)    # controparti (per imparare gli alias)


# ── Nomi ───────────────────────────────────────────────────────────────────────

def _senza_accenti(testo: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", testo) if not unicodedata.combining(c))


def parole(nome: Optional[str]) -> list:
    """Parole significative di un nome: maiuscolo, senza accenti e punteggiatura, sigle puntate unite
    ('C.I.L' → 'CIL', 'S.P.A.' → 'SPA'), senza forme societarie e articoli."""
    if not nome:
        return []
    return list(_parole(nome))


@lru_cache(maxsize=50_000)
def _parole(nome: str) -> tuple:
    """`parole()` memorizzata: gli stessi nomi (fornitori, controparti) si confrontano decine di migliaia di volte a
    richiesta negli estratti conto e negli abbinamenti. Tupla: il risultato in cache non si può modificare."""
    grezze = re.findall(r"[A-Z0-9]+", _senza_accenti(nome).upper())
    unite, sigla = [], ""
    for p in grezze:
        if len(p) == 1 and p.isalpha():
            sigla += p
            continue
        if sigla:
            unite.append(_chiudi_sigla(sigla))
            sigla = ""
        unite.append(p)
    if sigla:
        unite.append(_chiudi_sigla(sigla))
    return tuple(p for p in unite if p not in PAROLE_VUOTE and len(p) >= 2)


FORME_IN_SIGLA = ("SRLS", "SRL", "SPA", "SAS", "SNC")


def _chiudi_sigla(sigla: str) -> str:
    """Lettere singole unite: la forma societaria puntata finisce attaccata alla sigla ('B & T S.r.l.' → 'BTSRL',
    'E C. S.N.C.' → 'ECSNC'): si toglie, e si toglie anche la «e C.» (e compagni) che resta da sola."""
    for forma in FORME_IN_SIGLA:
        if sigla.endswith(forma) and len(sigla) > len(forma):
            sigla = sigla[:-len(forma)]
            break
    return "" if sigla in ("EC", "C") else sigla


@lru_cache(maxsize=50_000)
def normalizza_nome(nome: Optional[str]) -> str:
    return " ".join(parole(nome))


def _uguali(a: str, b: str) -> bool:
    """Stessa parola, o una troncata dell'altra (la banca tronca i nomi a 24–31 caratteri)."""
    if a == b:
        return True
    return min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))


# parole che da sole non dicono chi è il fornitore: 'ETS … UCM Italy' finiva su HP Italy ('HP' troppo corta, resta ITALY)
PAROLE_GENERICHE = frozenset({
    "ITALIA", "ITALY", "ITALIANA", "ITALIANO", "EUROPA", "EUROPE", "GROUP", "GRUPPO", "SERVICE", "SERVICES", "SERVIZI",
    "SERVIZIO", "INTERNATIONAL", "SOLUTIONS", "SYSTEM", "SYSTEMS", "HOTEL", "COMPANY", "TRADE", "TRADING",
})


def forza_nome(fornitore: str, controparte: Optional[str], alias: set = frozenset()) -> int:
    """2 = stesso fornitore (alias imparato, oppure tutte le parole o almeno due in comune);
    1 = una parola di almeno 4 lettere in comune **e** tutte le parole del nome in banca presenti nel nome del
    fornitore (es. 'GLAM' per 'GLAM Società Consortile', 'corif' per 'CORIF Impianti'); 0 = nessuna somiglianza.
    Ogni parola conta una volta sola da entrambe le parti: 'G - HASHTAG STEFANO DI STEFANO' prendeva la caparra resa a
    'GAGIUC ANDREI STEFAN' (STEFANO due volte = due parole in comune). Se l'unica parola in comune è generica (`PAROLE_GENERICHE`)
    serve anche una sigla corta uguale ('DM EUROPE SRL CATTOLICA') o tutto il nome in banca nel nome del fornitore.
    Fino al 05/11/2026 bastava una parola qualsiasi: 'CASTELLANA GIANNI' e 'GIANNI GIANMARCO' si scambiavano i
    pagamenti nel dettaglio fornitore (così anche ITALIA, SERVICE, SERVIZI, MARCO: 40 fornitori su 76)."""
    if not controparte:
        return 0
    if normalizza_nome(controparte) in alias:
        return 2
    pf = list(dict.fromkeys(p for p in parole(fornitore) if len(p) >= 3))
    pc = list(dict.fromkeys(parole(controparte)))
    if not pf or not pc:
        return 0
    comuni = [p for p in pf if any(_uguali(p, c) for c in pc)]
    usate = [c for c in pc if any(_uguali(p, c) for p in comuni)]          # parole della banca che hanno trovato
    tutta_la_banca = all(any(_uguali(c, p) for p in pf) for c in pc)
    sigle = {p for p in parole(fornitore) if len(p) < 3} & set(pc)          # 'DM' di DM EUROPE, 'HP' di HP Italy
    if len(comuni) == 1 and comuni[0] in PAROLE_GENERICHE and not sigle and not tutta_la_banca:
        return 0
    if (len(comuni) >= 2 and len(usate) >= 2) or (comuni and len(comuni) == len(pf)):
        return 2
    if any(len(p) >= 4 for p in comuni) and tutta_la_banca:
        return 1
    return 0


def numeri_citati(testo: str) -> set:
    """Numeri presenti nel testo (senza zeri iniziali), per riconoscere 'saldo ft 1762 1763'."""
    return {n.lstrip("0") for n in re.findall(r"\d+", testo or "") if n.strip("0")}


def numero_fattura(numero: Optional[str]) -> Optional[str]:
    """Parte numerica significativa del numero documento ('1/718' → '718', '00000942' → '942')."""
    if not numero:
        return None
    cifre = re.findall(r"\d+", numero)
    if not cifre:
        return None
    n = max(cifre, key=len).lstrip("0")
    return n if len(n) >= 2 else None


# ── Motore ─────────────────────────────────────────────────────────────────────

def _dist(m: MovimentoUscita, s_data: date) -> int:
    return abs((m.data - s_data).days)


def _somma(valori) -> Decimal:
    return sum(valori, Decimal("0"))


def abbina(scadenze: list, movimenti: list, alias: Optional[dict] = None, scartati: set = frozenset()) -> list:
    """Restituisce le proposte di abbinamento.

    `scadenze`: scadenze aperte da abbinare (già esclusi pareggi, fornitori saldati, residui, scadenze
    confermate o pagate a mano). `movimenti`: uscite bancarie non ancora usate da abbinamenti confermati.
    `alias`: {codice fornitore: {nome banca normalizzato}}. `scartati`: coppie (chiave, id movimento) che
    l'utente ha scartato, da non riproporre.
    """
    alias = alias or {}
    usate, usati = set(), set()
    proposte = []

    def libero(m, chiavi=()):
        return m.id not in usati and not any((k, m.id) in scartati for k in chiavi)

    def forza(s, m):
        return forza_nome(s.fornitore, m.controparte, alias.get(s.codice_fornitore, set()))

    def registra(chiavi, movs, stato, regola, nota=""):
        usate.update(chiavi)
        usati.update(m.id for m in movs)
        proposte.append(Proposta(chiavi=list(chiavi), movimenti=[m.id for m in movs], stato=stato, regola=regola,
                                 nota=nota, nomi_banca=sorted({m.controparte for m in movs if m.controparte})))

    per_canale = {"riba": [], "sdd": [], "bonifico": [], "assegno": []}
    for m in movimenti:
        if m.importo < 0 and m.canale:
            per_canale[m.canale].append(m)

    # 1. Ri.Ba.: gruppi per fornitore e data di scadenza
    gruppi = {}
    for s in scadenze:
        if CANALE_DI_MODALITA.get(s.tipo_pagamento) == "riba":
            gruppi.setdefault((s.codice_fornitore, s.data_scadenza), []).append(s)
    for (_, giorno), gruppo in sorted(gruppi.items(), key=lambda x: x[0][1]):
        cand = [m for m in per_canale["riba"] if libero(m, [s.chiave for s in gruppo])
                and _dist(m, giorno) <= FINESTRA["riba"] and forza(gruppo[0], m) >= 1]
        if not cand:
            continue
        sicuro = all(forza(gruppo[0], m) == 2 for m in cand)
        totale = _somma(s.importo for s in gruppo)
        # a) tutti gli addebiti del giorno = tutte le scadenze del gruppo
        if abs(_somma(-m.importo for m in cand) - totale) <= CENT:
            registra([s.chiave for s in gruppo], cand, "automatico" if sicuro else "proposto",
                     "riba_somma" if len(gruppo) > 1 else "riba")
            continue
        # b) abbinamenti 1:1 per importo
        resto = list(gruppo)
        for s in list(resto):
            pari = [m for m in cand if libero(m) and -m.importo == s.importo]
            if len(pari) == 1 and sum(1 for x in resto if x.importo == s.importo) == 1:
                registra([s.chiave], pari, "automatico" if forza(s, pari[0]) == 2 else "proposto", "riba")
                resto.remove(s)
        # c) un sottoinsieme degli addebiti = le scadenze rimaste
        if resto:
            tot_resto = _somma(s.importo for s in resto)
            liberi = [m for m in cand if libero(m)][:MAX_COMBINAZIONI]
            trovate = [c for k in range(1, len(liberi) + 1) for c in combinations(liberi, k)
                       if abs(_somma(-m.importo for m in c) - tot_resto) <= CENT]
            if len(trovate) == 1:
                registra([s.chiave for s in resto], list(trovate[0]), "proposto", "riba_somma",
                         "Somma degli addebiti Ri.Ba. del giorno uguale alle scadenze rimaste")

    # 2–3. Addebito diretto e bonifico, 1:1 per importo (modalità indicata o altra modalità)
    for canale in ("sdd", "bonifico"):
        for s in sorted((s for s in scadenze if s.chiave not in usate), key=lambda s: s.data_scadenza):
            principale = CANALE_DI_MODALITA.get(s.tipo_pagamento) == canale
            da, a = (-FINESTRA[canale], FINESTRA[canale]) if principale else FINESTRA_ALTRO
            cand = [m for m in per_canale[canale] if libero(m, [s.chiave]) and -m.importo == s.importo
                    and da <= (m.data - s.data_scadenza).days <= a]
            # nome diverso (es. 'La Fourchette' / 'GC RE THEFORK'): solo con la modalità indicata e un
            # solo pagamento di quell'importo nella finestra, sempre da confermare
            if not any(forza(s, m) >= 1 for m in cand):
                if principale and len(cand) == 1:
                    registra([s.chiave], cand, "proposto", canale,
                             "Nome in banca diverso da quello in Passcom: stesso importo e data compatibile")
                continue
            cand = [m for m in cand if forza(s, m) >= 1]
            cand.sort(key=lambda m: (-forza(s, m), _dist(m, s.data_scadenza)))
            m = cand[0]
            numero = numero_fattura(s.numero_documento)
            citato = bool(numero and numero in numeri_citati(m.testo))
            unico = len(cand) == 1 and sum(
                1 for x in scadenze if x.chiave not in usate and x.codice_fornitore == s.codice_fornitore
                and x.importo == s.importo) == 1
            sicuro = principale and unico and (forza(s, m) == 2 or citato)
            nota = "" if principale else f"Modalità diversa da quella in Passcom ({s.tipo_pagamento})"
            if not unico:
                nota = (nota + "; " if nota else "") + "Più scadenze o pagamenti con lo stesso importo"
            registra([s.chiave], [m], "automatico" if sicuro else "proposto",
                     canale if principale else "altra_modalita", nota)

    # 3b. Bonifico che paga più fatture citate nella causale
    for m in per_canale["bonifico"]:
        if not libero(m):
            continue
        citati = numeri_citati(m.testo)
        per_forn = {}
        for s in scadenze:
            if s.chiave in usate or numero_fattura(s.numero_documento) not in citati:
                continue
            if forza(s, m) >= 1 and -45 <= (m.data - s.data_scadenza).days <= 45:
                per_forn.setdefault(s.codice_fornitore, []).append(s)
        for gruppo in per_forn.values():
            if len(gruppo) > 1 and abs(_somma(s.importo for s in gruppo) + m.importo) <= CENT:
                sicuro = all(forza(s, m) == 2 for s in gruppo)
                registra([s.chiave for s in gruppo], [m], "automatico" if sicuro else "proposto", "bonifico_somma",
                         "Bonifico unico per più fatture citate nella causale")
                break

    # 3c. Bonifico fuori dalle finestre, di solito in ritardo: importo, nome e numero della fattura devono coincidere tutti
    # e tre e il pagamento dev'essere uno solo. Sempre da confermare
    for s in sorted((s for s in scadenze if s.chiave not in usate), key=lambda s: s.data_scadenza):
        numero = numero_fattura(s.numero_documento)
        inizio = s.data_documento or s.data_scadenza
        if not numero or numero in (str(inizio.year), str(s.data_scadenza.year)):       # '12/2026': resta solo l'anno
            continue
        cand = [m for m in per_canale["bonifico"] if libero(m, [s.chiave]) and -m.importo == s.importo
                and m.data >= inizio and forza(s, m) >= 1 and numero in numeri_citati(DATA_NEL_TESTO.sub(" ", m.testo))]
        gemelle = [x for x in scadenze if x.chiave not in usate and x.codice_fornitore == s.codice_fornitore
                   and x.importo == s.importo and numero_fattura(x.numero_documento) == numero]
        if len(cand) == 1 and len(gemelle) == 1:
            giorni = (cand[0].data - s.data_scadenza).days
            registra([s.chiave], cand, "proposto", "bonifico",
                     f"Pagato {abs(giorni)} giorni {'dopo la' if giorni >= 0 else 'prima della'} scadenza: stesso importo e "
                     "numero della fattura citato")

    # 4. Assegni: nessun nome in banca, solo importo e data → sempre da confermare, solo se univoco
    for s in sorted((s for s in scadenze if s.chiave not in usate), key=lambda s: s.data_scadenza):
        inizio = (s.data_documento or s.data_scadenza) - timedelta(days=5)
        cand = [m for m in per_canale["assegno"] if libero(m, [s.chiave]) and -m.importo == s.importo
                and inizio <= m.data <= s.data_scadenza + timedelta(days=FINESTRA_ALTRO[1])]
        stesso_importo = [x for x in scadenze if x.chiave not in usate and x.importo == s.importo]
        if len(cand) == 1 and len(stesso_importo) == 1:
            registra([s.chiave], cand, "proposto", "assegno",
                     "Assegno: la banca non riporta il beneficiario, verificare")

    return proposte
