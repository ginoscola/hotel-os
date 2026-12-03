"""Fatture ricevute ↔ scadenzario Passcom (modulo Tesoreria, Fase 5, blocco B). Funzioni pure, nessun accesso DB.

**Numero in Passcom** = ultime 6 cifre del numero della fattura, senza zeri iniziali (verificato su 1.107 coppie
reali: 'BA046401' → '46401', '991/2026' → '912026', '351697231' → '697231'). Una fattura è nello scadenzario se
c'è una scadenza con lo stesso numero Passcom e la stessa data documento, di un fornitore con nome compatibile (o
già abbinato a quella partita IVA). Sui dati 2025–2026 si trovano 1.122 delle 1.143 scadenze Passcom: le altre
21 sono fatture estere (Meta, Google) che lo SDI mostra solo come autofattura.

**Stato** di una fattura (in quest'ordine, decisione dell'utente 05/11/2026 per "da registrare"):
`autofattura` (TD16–19…, non è un debito) · `in_scadenzario` (la segue Passcom) · `pagata_banca` · `pagata_manuale` ·
`pagata_carta` (fornitore pagato sempre con carta) · `da_confermare` (pagamento proposto) · `da_registrare` (ricevuta
dopo l'ultima data di registrazione dello studio − 15 giorni: debito certo non ancora registrato) · `chiusa` (ricevuta
prima: non più aperta in Passcom, quindi registrata e chiusa dallo studio). Senza fotografia Passcom: `chiusa`.
Scelta dell'utente (05/11/2026): nessuno stato intermedio "da verificare" per le assenti da Passcom senza pagamento
trovato (sui dati veri erano quasi tutte già chiuse e pagate con carta, contanti o bonifici cumulativi).
Le rate ricevute fino a 60 giorni prima del limite si cercano comunque in banca (`da_abbinare`): stato "pagata"
invece di "chiusa" e dati per i tempi di pagamento.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Optional

ZERO = Decimal("0.00")
GIORNI_MARGINE_REGISTRAZIONE = 15
GIORNI_RICERCA_BANCA = 60
GIORNI_PAGAMENTO_RIPIEGO = 30
PREFISSO_CHIAVE = "XML:"

STATI_DEBITO = ("da_registrare",)        # entrano in previsione ("da confermare" ha già un pagamento probabile in banca)
STATI_PAGATA = ("pagata_banca", "pagata_manuale", "pagata_carta")

# ModalitaPagamento FatturaPA → modalità come in Passcom (per il motore di abbinamento con la banca)
MODALITA_PASSCOM = {
    "MP12": "RIC.BANC.", "MP05": "BONIFICO", "MP19": "ADDEB. C/C", "MP20": "ADDEB. C/C", "MP21": "ADDEB. C/C",
    "MP02": "ASSEGNO", "MP01": "CONTANTI", "MP08": "CARTA", "MP09": "RID",
}
NOMI_MODALITA = {
    "MP01": "Contanti", "MP02": "Assegno", "MP05": "Bonifico", "MP08": "Carta", "MP12": "Ri.Ba.",
    "MP19": "Addebito diretto", "MP20": "Addebito diretto", "MP21": "Addebito diretto",
}
CATEGORIA_DI_MODALITA = {"RIC.BANC.": "fornitori_riba", "ADDEB. C/C": "fornitori_sdd", "ASSEGNO": "assegni"}


def numero_passcom(numero: Optional[str]) -> str:
    """Numero della fattura come lo registra Passcom: ultime 6 cifre, senza zeri iniziali."""
    return "".join(re.findall(r"\d", numero or ""))[-6:].lstrip("0")


def chiave_rata(impronta: str, numero_rata: int) -> str:
    return f"{PREFISSO_CHIAVE}{impronta}#{numero_rata}"


def limite_da_registrare(ultima_registrazione: Optional[date]) -> Optional[date]:
    return ultima_registrazione - timedelta(days=GIORNI_MARGINE_REGISTRAZIONE) if ultima_registrazione else None


def indice_passcom(scadenze) -> dict:
    """{(numero Passcom, data documento): [scadenze]} senza pareggi."""
    out = defaultdict(list)
    for s in scadenze:
        if not s.pareggio and s.numero_documento and s.data_documento:
            out[(s.numero_documento.lstrip("0"), s.data_documento)].append(s)
    return out


def trova_in_passcom(fattura, indice: dict, codice_noto: Optional[str], forza_nome) -> list:
    """Scadenze Passcom della fattura: stesso numero e data, nome compatibile o codice fornitore già noto."""
    righe = indice.get((numero_passcom(fattura.numero), fattura.data_documento), [])
    return [s for s in righe if (codice_noto and s.codice_fornitore == codice_noto)
            or forza_nome(fattura.cedente_denominazione, s.fornitore) >= 1]


_NULLA_DOVUTO = re.compile(r"NULLA\s+(?:E'?|È)?\s*DOVUTO", re.I)
_OMAGGIO_SENZA_RIVALSA = re.compile(r"OMAGGI.*SENZA\b.{0,40}RIVALSA", re.I | re.S)


def omaggio_senza_rivalsa(f) -> bool:
    """Cessione gratuita senza rivalsa dell'IVA: la fattura ha importi e rata (anche con IBAN), ma al fornitore non
    si paga nulla; lo dice solo la causale. Caso reale CHS 155/OMA del 02/04/2026, 54,11 €: "SENZA OBBLIGO DI
    RIVALSA IVA ART. 18 DPR 633/72 — NULLA E' DOVUTO AL CEDENTE". Ricerca stretta: "non … dovuto" prenderebbe le
    condizioni di vendita di altri fornitori."""
    causale = getattr(f, "causale", None) or ""
    return bool(_NULLA_DOVUTO.search(causale) or _OMAGGIO_SENZA_RIVALSA.search(causale))


def importo_dovuto(fattura, scadenze_passcom: list) -> Optional[Decimal]:
    """Importo da pagare secondo la fattura elettronica quando è **minore** di quello registrato in Passcom, altrimenti
    None. Caso reale (03/12/2026): Sky 351697231, totale 724,68 € ma una sola rata da 120,56 € (il resto scalato da Sky)
    → Passcom teneva aperti 604,12 € mai dovuti; Adriagelo, rate 52,40 € sotto il totale, pareggi dello studio uguali
    alle rate → 157,20 € di falso scaduto; CHS 3031/I, fattura a saldo di un ordine già pagato con la fattura
    d'anticipo: totale 0,00 € senza rate, in Passcom 1.339,50 €. Da pagare come in `rate_da_pagare()`: somma delle rate
    se tutte valorizzate, altrimenti totale − ritenuta. Solo con una scadenza Passcom per la fattura (con più rate non
    si sa a quale togliere la differenza); mai per note di credito e autofatture, mai per alzare l'importo di Passcom."""
    if fattura.nota_credito or fattura.autofattura or len(scadenze_passcom) != 1:
        return None
    if omaggio_senza_rivalsa(fattura):
        dovuto = ZERO
    elif fattura.rate and all(r.importo is not None for r in fattura.rate):
        dovuto = sum((r.importo for r in fattura.rate), ZERO)
    else:
        dovuto = fattura.totale - (fattura.ritenuta or ZERO)
    passcom = scadenze_passcom[0].importo
    return dovuto if ZERO <= dovuto < passcom - Decimal("0.01") else None


def giorni_abituali(fatture_rate) -> dict:
    """{partita IVA: giorni tipici tra data documento e scadenza} dalle rate con data delle sue fatture."""
    per_piva = defaultdict(list)
    for piva, data_doc, data_scad in fatture_rate:
        if piva and data_scad and data_doc and data_scad >= data_doc:
            per_piva[piva].append((data_scad - data_doc).days)
    return {p: int(median(v)) for p, v in per_piva.items()}


@dataclass
class RataXml:
    """Rata da pagare di una fattura non registrata: stessi attributi di una scadenza Passcom per il motore."""
    chiave: str
    impronta: str
    numero_rata: int
    data_scadenza: date
    data_stimata: bool                  # scadenza assente nel file: data documento + giorni abituali
    tipo_pagamento: str                 # modalità alla Passcom (RIC.BANC., BONIFICO...)
    codice_fornitore: str               # codice Passcom se noto, altrimenti 'PIVA:...'
    fornitore: str
    importo: Decimal                    # negativo per le note di credito
    numero_documento: Optional[str]
    data_documento: Optional[date]


def rate_da_pagare(f, codice_fornitore: str, giorni: Optional[int]) -> list:
    """Rate di una fattura. Da pagare = Σ rate del file (al netto di ritenute, acconti...), altrimenti
    totale − ritenuta. Senza data di scadenza: data documento + giorni abituali del fornitore (o 30). Omaggio senza
    rivalsa IVA: nessuna rata (non è un debito)."""
    if omaggio_senza_rivalsa(f):
        return []
    segno = -1 if f.nota_credito else 1
    ripiego = f.data_documento + timedelta(days=giorni if giorni is not None else GIORNI_PAGAMENTO_RIPIEGO)
    rate = [r for r in f.rate if r.importo is not None]
    if not rate or len(rate) != len(f.rate):
        modalita = next((r.modalita for r in f.rate if r.modalita), None)
        data = next((r.data_scadenza for r in f.rate if r.data_scadenza), None)
        voci = [(1, modalita, data, f.totale - (f.ritenuta or ZERO))]
    else:
        voci = [(r.numero, r.modalita, r.data_scadenza, r.importo) for r in rate]
    out = []
    for numero, modalita, data, importo in voci:
        if importo == 0:
            continue
        out.append(RataXml(
            chiave=chiave_rata(f.impronta, numero), impronta=f.impronta, numero_rata=numero,
            data_scadenza=data or ripiego, data_stimata=data is None,
            # senza modalità nel file nessun canale principale: in banca si cerca con la finestra larga, da confermare
            tipo_pagamento=MODALITA_PASSCOM.get(modalita, "BONIFICO") if modalita else "NON INDICATA",
            codice_fornitore=codice_fornitore, fornitore=f.cedente_denominazione, importo=segno * abs(importo),
            numero_documento=f.numero, data_documento=f.data_documento,
        ))
    return out


# Integrazioni (TD16 reverse charge interno, TD17 servizi dall'estero, TD18 beni UE, TD19 beni ex art. 17): nei dati reali
# sono tutte acquisti da fornitori esteri o venditori online (Maisons du Monde, Amazon, venditori cinesi) la cui fattura
# originale non è nello SDI (verificato 09/11/2026 su 411 integrazioni: nessun originale presente), quindi sono l'unica
# traccia dell'acquisto e si assegnano alle spese straordinarie.
TIPI_ESTERI_ASSEGNABILI = ("TD16", "TD17", "TD18", "TD19")


def assegnabile_a_spesa(f) -> bool:
    return not f.autofattura or f.tipo_documento in TIPI_ESTERI_ASSEGNABILI


def rata_estera(f) -> RataXml:
    """Spesa di un acquisto dall'estero: l'imponibile (l'IVA dell'integrazione è a debito e a credito insieme, al
    fornitore estero si paga solo l'imponibile), alla data della fattura originale. Modalità e data di pagamento le
    inserisce l'utente."""
    originale = next((c for c in (f.fatture_collegate or []) if c.get("data")), None)
    try:
        data = date.fromisoformat(originale["data"]) if originale else f.data_documento
    except ValueError:
        data = f.data_documento
    return RataXml(chiave=chiave_rata(f.impronta, 1), impronta=f.impronta, numero_rata=1, data_scadenza=data,
                   data_stimata=False, tipo_pagamento="NON INDICATA", codice_fornitore=f"PIVA:{f.cedente_piva}",
                   fornitore=f.cedente_denominazione, importo=f.imponibile if f.imponibile is not None else f.totale,
                   numero_documento=f.numero, data_documento=f.data_documento)


def stato_fattura(f, in_passcom: bool, stati_abbinamento: set, pagata_a_mano: bool, carta: bool,
                  limite: Optional[date], oggi: date) -> str:
    """`stati_abbinamento`: stati degli abbinamenti con la banca delle rate della fattura. Ordine nel docstring."""
    if f.autofattura:
        return "autofattura"
    if in_passcom:
        return "in_scadenzario"
    if stati_abbinamento & {"automatico", "confermato"}:
        return "pagata_banca"
    if pagata_a_mano:
        return "pagata_manuale"
    if carta:
        return "pagata_carta"
    if "proposto" in stati_abbinamento:
        return "da_confermare"
    if limite and data_ricevuta(f) >= limite:
        return "da_registrare"
    return "chiusa"


def data_ricevuta(f) -> date:
    return f.data_ricezione.date() if f.data_ricezione else f.data_documento


def impronta_da_chiave(chiave: str) -> Optional[str]:
    if not chiave.startswith(PREFISSO_CHIAVE):
        return None
    return chiave[len(PREFISSO_CHIAVE):].rsplit("#", 1)[0]


def da_abbinare(ricevuta: date, limite: Optional[date], oggi: date) -> bool:
    """Si cercano in banca le fatture ricevute da 60 giorni prima del limite in poi; le più vecchie no (chiuse)."""
    return ricevuta >= (limite or oggi) - timedelta(days=GIORNI_RICERCA_BANCA)


def compensa_note(rate: list) -> list:
    """Debiti da registrare per fornitore: le note di credito riducono le rate dello stesso fornitore dalla più
    vicina; il credito che avanza si ignora (non è un incasso). Restituisce [(rata, importo residuo > 0)]."""
    per_forn = defaultdict(list)
    for r in rate:
        per_forn[r.codice_fornitore].append(r)
    out = []
    for gruppo in per_forn.values():
        credito = -sum((r.importo for r in gruppo if r.importo < 0), ZERO)
        for r in sorted((r for r in gruppo if r.importo > 0), key=lambda r: r.data_scadenza):
            usato = min(credito, r.importo)
            credito -= usato
            if r.importo - usato > 0:
                out.append((r, r.importo - usato))
    return sorted(out, key=lambda x: x[0].data_scadenza)
