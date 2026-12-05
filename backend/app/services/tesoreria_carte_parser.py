"""Lettura degli estratti conto PDF delle carte (Tesoreria, v4.46.0): American Express, Carta BCC (Numia), prepagata
TASCA. Funzioni pure e deterministiche (testo del PDF con pdfplumber, poi espressioni regolari): nessun servizio
esterno, nessuna AI.

Convenzione: `importo` > 0 = uscita dalla carta (spesa, costo della carta), < 0 = entrata (accredito, storno,
ricarica della prepagata). Il pagamento dell'estratto precedente ("ADDEBITO IN C/C") non è una riga: in banca c'è già.

Controllo di quadratura (blocca l'import se non torna):
- Amex: somma delle righe = addebiti registrati − (accrediti − pagamenti dell'estratto precedente);
- BCC: per ogni carta somma delle righe = "TOTALE OPERAZIONI"; saldo attuale = precedente − addebito + carte + costi;
- TASCA (lista movimenti): somma delle righe = −"Totale Movimenti" (se stampato).

Saldo da scrivere in Tesoreria (`saldo`, `data_saldo`): carte di credito = importo dovuto alla chiusura; prepagata =
"Disponibilità" al momento in cui la lista è stata scaricata (data di creazione del PDF, v4.50.0).
"""

import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

ZERO = Decimal("0.00")

# righe che sono costi della carta, non spese presso un fornitore
RE_COSTO = re.compile(r"IMPOSTA DI BOLLO|QUOTA ASSOCIATIVA|QUOTA ANNUALE|COMMISSIONE|SPESE TRANSAZ|INTERESSI|"
                      r"CANONE|SPESE DI INVIO|SPESE ESTRATTO", re.I)
RE_PAGAMENTO = re.compile(r"ADDEBITO IN C/C", re.I)


class ErroreCarta(Exception):
    """Estratto conto non riconosciuto o illeggibile: messaggio per l'utente."""


@dataclass
class RigaCarta:
    data_operazione: date
    data_registrazione: Optional[date]
    descrizione: str
    importo: Decimal
    tipo: str                               # spesa | costo | ricarica
    carta: Optional[str] = None
    importo_valuta: Optional[Decimal] = None
    valuta: Optional[str] = None
    ora: Optional[str] = None               # prepagata: distingue due spese uguali nello stesso giorno
    impronta: str = ""


@dataclass
class EstrattoCarta:
    formato: str                            # amex | bcc | tasca
    numero_carta: Optional[str]
    data_chiusura: Optional[date]
    periodo_da: Optional[date]
    periodo_a: Optional[date]
    importo_dovuto: Optional[Decimal]
    data_addebito: Optional[date]
    righe: list = field(default_factory=list)
    controllo: Optional[dict] = None        # {atteso, letto, ok, dettaglio}
    avvisi: list = field(default_factory=list)
    disponibilita: Optional[Decimal] = None  # prepagata: saldo della carta quando la lista è stata scaricata
    data_creazione: Optional[date] = None    # prepagata: data di creazione del PDF (metadati)

    @property
    def data_saldo(self) -> Optional[date]:
        """Giorno del saldo da scrivere in Tesoreria (None = nessun saldo)."""
        if self.formato == "tasca":
            return self.data_creazione if self.disponibilita is not None else None
        return self.data_chiusura if self.importo_dovuto is not None else None

    @property
    def saldo(self) -> Optional[Decimal]:
        return self.disponibilita if self.formato == "tasca" else self.importo_dovuto


# ── Utilità ─────────────────────────────────────────────────────────────────────

def euro_it(testo: str) -> Decimal:
    """'1.234,56' / '-3.228,22' → Decimal."""
    return Decimal(testo.replace(".", "").replace(",", "."))


def euro_punto(testo: str) -> Decimal:
    """'-113.92' / '1,234.56' (prepagata) → Decimal."""
    return Decimal(testo.replace(",", ""))


def _data(testo: str, formato: str) -> date:
    return datetime.strptime(testo, formato).date()


def _righe(testo: str) -> list:
    return [" ".join(r.split()) for r in testo.splitlines()]


def _tipo(descrizione: str, importo: Decimal) -> str:
    return "costo" if RE_COSTO.search(descrizione) else "spesa"


def data_creazione_pdf(contenuto: bytes) -> Optional[date]:
    """Data di creazione dai metadati del PDF ('D:20260802162801+02'00'' → 02/08/2026); None se assente."""
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(contenuto)) as pdf:
            m = re.match(r"D:(\d{8})", str(pdf.metadata.get("CreationDate") or ""))
        return datetime.strptime(m.group(1), "%Y%m%d").date() if m else None
    except Exception:                       # metadati illeggibili: il saldo va inserito a mano (avviso)
        return None


def testo_pdf(contenuto: bytes) -> str:
    """Testo del PDF pagina per pagina, con l'impaginazione (le colonne restano sulla stessa riga)."""
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(contenuto)) as pdf:
            return "\n".join((p.extract_text(layout=True) or "") for p in pdf.pages)
    except Exception as e:                  # PDF rotto o non PDF
        raise ErroreCarta(f"File non leggibile come PDF: {e}")


def assegna_impronte(formato: str, righe: list) -> None:
    """Impronta di ogni riga: stessi dati → stessa impronta in ogni file (anche liste che si sovrappongono); due righe
    identiche nello stesso file restano distinte con il numero di occorrenza."""
    visti = Counter()
    for r in righe:
        chiave = "|".join([formato, r.carta or "", r.data_operazione.isoformat(),
                           r.data_registrazione.isoformat() if r.data_registrazione else "",
                           " ".join(r.descrizione.upper().split()), str(r.importo), r.ora or ""])
        visti[chiave] += 1
        r.impronta = hashlib.sha256(f"{chiave}|{visti[chiave]}".encode()).hexdigest()


def riconosci(testo: str) -> str:
    if "americanexpress" in testo.replace(" ", "").lower():
        return "amex"
    if "cartabcc" in testo.replace(" ", "").lower() or "Numia S.p.A." in testo:
        return "bcc"
    if "Lista Movimenti" in testo and "Numero Carta" in testo:
        return "tasca"
    raise ErroreCarta("Estratto conto non riconosciuto: sono supportati American Express, Carta BCC e la lista "
                      "movimenti della prepagata TASCA")


# ── American Express ────────────────────────────────────────────────────────────

RE_AMEX_RIGA = re.compile(r"^(\d\d\.\d\d\.\d\d) (\d\d\.\d\d\.\d\d) (.+?) (-?[\d.]+,\d\d)( CR)?$")


def leggi_amex(testo: str) -> EstrattoCarta:
    righe_testo = _righe(testo)
    tutto = " ".join(righe_testo)
    m = re.search(r"x{4}-x{6}-(\d{4,5}) (\d\d\.\d\d\.\d{4}) (\d\d\.\d\d\.\d{4})", tutto)
    if not m:
        raise ErroreCarta("Estratto American Express: numero di carta e data di chiusura non trovati")
    numero, chiusura = m.group(1), _data(m.group(2), "%d.%m.%Y")
    r = re.search(r"(-?[\d.]+,\d\d) - (-?[\d.]+,\d\d) \+ (-?[\d.]+,\d\d) = (-?[\d.]+,\d\d) (-?[\d.]+,\d\d) EUR", tutto)
    if not r:
        raise ErroreCarta("Estratto American Express: riquadro dei totali (saldo precedente, accrediti, addebiti) "
                          "non trovato")
    _prec, accrediti, addebiti, _attuale, dovuto = (euro_it(x) for x in r.groups())
    p = re.search(r"periodo (\d\d\.\d\d\.\d{4}) ?- ?(\d\d\.\d\d\.\d{4})", tutto)
    a = re.search(r"buon fine il ?(\d\d\.\d\d\.\d{4})", tutto)
    est = EstrattoCarta("amex", numero, chiusura, _data(p.group(1), "%d.%m.%Y") if p else None,
                        _data(p.group(2), "%d.%m.%Y") if p else chiusura, dovuto,
                        _data(a.group(1), "%d.%m.%Y") if a else None)
    pagamenti = ZERO
    for i, riga in enumerate(righe_testo):
        x = RE_AMEX_RIGA.match(riga)
        if not x:
            continue
        importo = euro_it(x.group(4))
        accredito = bool(x.group(5)) or (i + 1 < len(righe_testo) and righe_testo[i + 1] == "CR")
        descrizione = x.group(3)
        if RE_PAGAMENTO.search(descrizione):
            pagamenti += importo
            continue
        valuta = re.search(r" (-?[\d.]+,\d\d)$", descrizione)       # colonna "importo in valuta non Euro"
        importo_valuta = None
        if valuta:
            importo_valuta, descrizione = euro_it(valuta.group(1)), descrizione[:valuta.start()]
        if accredito:
            importo = -importo
        est.righe.append(RigaCarta(_data(x.group(1), "%d.%m.%y"), _data(x.group(2), "%d.%m.%y"), descrizione,
                                   importo, _tipo(descrizione, importo), carta=numero, importo_valuta=importo_valuta))
    atteso = addebiti - (accrediti - pagamenti)
    letto = sum((x.importo for x in est.righe), ZERO)
    est.controllo = {"atteso": atteso, "letto": letto, "ok": atteso == letto,
                     "dettaglio": "addebiti registrati − accrediti diversi dal pagamento dell'estratto precedente"}
    return est


# ── Carta BCC (Numia) ───────────────────────────────────────────────────────────

RE_BCC_RIGA = re.compile(r"^(\d\d/\d\d/\d{4}) (\d\d/\d\d/\d{4}) (.+?) (-?[\d.]+,\d\d)$")
RE_BCC_SOLO_IMPORTO = re.compile(r"^(\d\d/\d\d/\d{4}) (\d\d/\d\d/\d{4}) (-?[\d.]+,\d\d)$")


def _data_bcc_doppia(testo: str) -> Optional[date]:
    """La data dell'estratto è stampata in grassetto e il PDF ha ogni carattere due volte ('2 288//0055//22002266'):
    tolti gli spazi, coppie di caratteri uguali → '28/05/2026'."""
    for riga in testo.splitlines():
        s = riga.replace(" ", "")
        m = re.search(r"(\d{4}//\d{4}//\d{8})", s)
        if m:
            doppia = m.group(1)
            if all(doppia[i] == doppia[i + 1] for i in range(0, len(doppia), 2)):
                try:
                    return _data(doppia[::2], "%d/%m/%Y")
                except ValueError:
                    return None
    return None


def leggi_bcc(testo: str) -> EstrattoCarta:
    righe_testo = _righe(testo)
    tutto = " ".join(righe_testo)
    attuale = re.search(r"SALDO ATTUALE A VS\. DEBITO (-?[\d.]+,\d\d)", tutto)
    if not attuale:
        raise ErroreCarta("Estratto Carta BCC: saldo attuale non trovato")
    precedente = re.search(r"SALDO PRECEDENTE A VS\. DEBITO (-?[\d.]+,\d\d)", tutto)
    valuta_addebito = re.search(r"Valuta: ?(\d\d/\d\d/\d{4})", tutto)
    est = EstrattoCarta("bcc", None, _data_bcc_doppia(testo), None, None, euro_it(attuale.group(1)),
                        _data(valuta_addebito.group(1), "%d/%m/%Y") if valuta_addebito else None)
    carta, totali, pagamenti = None, {}, ZERO
    for i, riga in enumerate(righe_testo):
        c = re.search(r"Carta Numero: \d{4} \*{4} \*{4} (\d{4})", riga)
        if c:
            carta = c.group(1)
            continue
        if carta and riga.startswith("Nominativo:"):
            nome = riga.split(":", 1)[1].strip()
            carta = f"{carta} {nome}"[:60]
            continue
        t = re.match(r"TOTALE OPERAZIONI (-?[\d.]+,\d\d)$", riga)
        if t and carta:
            totali[carta] = totali.get(carta, ZERO) + euro_it(t.group(1))
            continue
        x = RE_BCC_RIGA.match(riga)
        valuta = importo_valuta = None
        if x:
            data_op, data_reg, descrizione, importo = x.group(1), x.group(2), x.group(3), euro_it(x.group(4))
        else:
            x = RE_BCC_SOLO_IMPORTO.match(riga)     # spesa in valuta: descrizione sopra, "20,00 USD" sotto
            if not x:
                continue
            data_op, data_reg, importo = x.group(1), x.group(2), euro_it(x.group(3))
            descrizione = righe_testo[i - 1] if i else ""
            v = re.match(r"^(-?[\d.]+,\d\d) ([A-Z]{3})$", righe_testo[i + 1] if i + 1 < len(righe_testo) else "")
            if v:
                importo_valuta, valuta = euro_it(v.group(1)), v.group(2)
        if RE_PAGAMENTO.search(descrizione):
            pagamenti += importo
            continue
        # prima pagina: "Commissioni, spese e piani rateali" (bollo, quote) prima delle pagine delle singole carte
        est.righe.append(RigaCarta(_data(data_op, "%d/%m/%Y"), _data(data_reg, "%d/%m/%Y"), descrizione, importo,
                                   _tipo(descrizione, importo), carta=carta,
                                   importo_valuta=importo_valuta, valuta=valuta))
    if not est.righe and not totali:
        raise ErroreCarta("Estratto Carta BCC: nessuna operazione letta")
    date_reg = [r.data_registrazione for r in est.righe if r.data_registrazione]
    est.periodo_da = min((r.data_operazione for r in est.righe), default=None)
    est.periodo_a = est.data_chiusura or max(date_reg, default=None)
    if est.data_chiusura is None:
        est.data_chiusura = max(date_reg, default=None)
        est.avvisi.append("Data dell'estratto non letta: usata l'ultima data di registrazione")
    est.numero_carta = ", ".join(sorted(totali)) or None
    # controlli: ogni carta con il suo totale; saldo attuale = precedente − addebito + carte + costi
    dettagli, ok = [], True
    for c, totale in totali.items():
        letto = sum((r.importo for r in est.righe if r.carta == c), ZERO)
        if letto != totale:
            ok = False
            dettagli.append(f"carta {c}: lette {letto}, stampato {totale}")
    letto = sum((r.importo for r in est.righe), ZERO)
    atteso = est.importo_dovuto - (euro_it(precedente.group(1)) if precedente else ZERO) - pagamenti
    if letto != atteso:
        ok = False
        dettagli.append(f"saldo: lette {letto}, attese {atteso}")
    est.controllo = {"atteso": atteso, "letto": letto, "ok": ok,
                     "dettaglio": "; ".join(dettagli) or "totali delle carte e saldo attuale"}
    return est


# ── Prepagata TASCA (lista movimenti) ───────────────────────────────────────────

RE_TASCA_INIZIO = re.compile(r"^(\d\d/\d\d/\d{4}) (\d\d/\d\d/\d{4}) ?(.*)$")
RE_TASCA_IMPORTI = re.compile(r"(-?[\d,]*\d\.\d\d) (-?[\d,]*\d\.\d\d) (-?[\d,]*\d\.\d\d) ([A-Z]{3})")
RE_ORA = re.compile(r"\b(\d\d:\d\d:\d\d)\b")


def leggi_tasca(testo: str) -> EstrattoCarta:
    righe_testo = _righe(testo)
    tutto = " ".join(righe_testo)
    n = re.search(r"Numero Carta (\d{6}\*+\d{4})", tutto)
    est = EstrattoCarta("tasca", n.group(1)[-4:] if n else None, None, None, None, None, None)
    disp = re.search(r"Disponibilit\S* (-?[\d,]*\d\.\d\d) EUR", tutto)
    est.disponibilita = euro_punto(disp.group(1)) if disp else None
    totale = re.search(r"Totale Movimenti (-?[\d,]*\d\.\d\d) EUR", tutto)
    # solo i movimenti: dopo "Totale Movimenti" c'è la lista delle autorizzazioni (spese non ancora contabilizzate)
    fine_lista = next((i for i, r in enumerate(righe_testo) if "Totale Movimenti" in r), len(righe_testo))
    inizi = [i for i, r in enumerate(righe_testo[:fine_lista + 1]) if RE_TASCA_INIZIO.match(r)]
    for k, i in enumerate(inizi):
        fine = inizi[k + 1] if k + 1 < len(inizi) else len(righe_testo)
        blocco = [r for r in righe_testo[i:fine] if r and not r.startswith("Pag.") and "Data acquisto" not in r
                  and "registrazione originale" not in r and not r.startswith("Data Importo")]
        x = RE_TASCA_INIZIO.match(blocco[0])
        # l'ultimo movimento della lista si portava dietro il piè di pagina ("Totale Movimenti -923.32 EUR Lista
        # Autorizzazioni… NOTA: …"): si taglia lì
        testo_blocco = " ".join([x.group(3)] + blocco[1:]).split("Totale Movimenti")[0]
        importi = RE_TASCA_IMPORTI.search(testo_blocco)
        if not importi:
            est.avvisi.append(f"Movimento del {x.group(1)} senza importo leggibile: saltato")
            continue
        ora = RE_ORA.search(testo_blocco)
        descrizione = " ".join(RE_ORA.sub(" ", RE_TASCA_IMPORTI.sub(" ", testo_blocco)).split())
        euro, commissione = euro_punto(importi.group(2)), euro_punto(importi.group(3))
        data_op, data_reg = _data(x.group(1), "%d/%m/%Y"), _data(x.group(2), "%d/%m/%Y")
        ricarica = euro > 0 and "RICARICA" in descrizione.upper()
        est.righe.append(RigaCarta(data_op, data_reg, descrizione, -euro,
                                   "ricarica" if ricarica else _tipo(descrizione, -euro), carta=est.numero_carta,
                                   importo_valuta=euro_punto(importi.group(1)) if importi.group(4) != "EUR" else None,
                                   valuta=importi.group(4) if importi.group(4) != "EUR" else None,
                                   ora=ora.group(1) if ora else None))
        if commissione:
            est.righe.append(RigaCarta(data_op, data_reg, f"Commissione – {descrizione}", -commissione, "costo",
                                       carta=est.numero_carta, ora=ora.group(1) if ora else None))
    if not est.righe:
        raise ErroreCarta("Lista movimenti della prepagata: nessun movimento letto")
    est.periodo_da = min(r.data_operazione for r in est.righe)
    est.periodo_a = max(r.data_operazione for r in est.righe)
    if totale:
        atteso, letto = -euro_punto(totale.group(1)), sum((r.importo for r in est.righe), ZERO)
        est.controllo = {"atteso": atteso, "letto": letto, "ok": letto == atteso, "dettaglio": "Totale Movimenti"}
    else:
        est.avvisi.append("Lista movimenti senza «Totale Movimenti»: nessun controllo di quadratura")
    autorizzazioni = re.search(r"Totale Autorizzazioni (-?[\d,]*\d\.\d\d) EUR", tutto)
    if autorizzazioni and euro_punto(autorizzazioni.group(1)) != ZERO:
        est.avvisi.append(f"Spese in attesa di contabilizzazione ({autorizzazioni.group(1)} €): non sono nella lista, "
                          "arriveranno con la prossima (la disponibilità le comprende già)")
    if est.disponibilita is None:
        est.avvisi.append("Disponibilità della carta non trovata: saldo da inserire a mano")
    return est


LETTORI = {"amex": leggi_amex, "bcc": leggi_bcc, "tasca": leggi_tasca}


def leggi_estratto(testo: str) -> EstrattoCarta:
    est = LETTORI[riconosci(testo)](testo)
    assegna_impronte(est.formato, est.righe)
    return est


def leggi_pdf(contenuto: bytes) -> EstrattoCarta:
    est = leggi_estratto(testo_pdf(contenuto))
    if est.formato == "tasca":
        est.data_creazione = data_creazione_pdf(contenuto)
        if est.disponibilita is not None and est.data_creazione is None:
            est.avvisi.append("Data in cui è stata scaricata la lista non leggibile: saldo da inserire a mano")
    return est
