"""Cash Flow — PDF delle fatture originali dei fornitori esteri (Google, Meta, Canva, OpenAI, venditori Amazon…)
abbinati alle autofatture dello studio (TD16–TD19, v4.57.0; TD16 dalla v4.57.1: lo studio la usa anche per Meta,
Maisons du Monde e i venditori Amazon). Funzioni pure: testo con pdfplumber, nessun servizio esterno.

L'autofattura cita la fattura estera in `DatiFattureCollegate` (salvate in `fatture_collegate`): numero **abbreviato**
(lo studio scrive solo le ultime cifre: Google 5738066300 → "66300", Canva 05043-26748047 → "48047", OpenAI
"D9641757 0031" → "70031" (spazio tolto), venditori Amazon IT60006GNB0OHI → "6GNB0OHI" (lettere comprese); per Meta
sono le ultime cifre dell'ID transazione) e data della fattura estera.

Abbinamento (`abbina()`):
1. la data della fattura collegata è tra le date scritte nel PDF **e** l'ultimo gruppo alfanumerico del numero
   collegato (almeno 3 caratteri, almeno una cifra) è la parte finale di un codice del PDF (codici = gruppi di lettere
   e cifre, più i gruppi di cifre separati da uno spazio o un trattino riuniti);
2. in mancanza, solo per numeri collegati di almeno 5 cifre: numero come sopra **e** imponibile dell'autofattura tra
   gli importi del PDF (la data scritta dallo studio può essere sbagliata);
3. più candidate: restano quelle con l'imponibile tra gli importi del PDF; se non è una sola, niente abbinamento.
L'importo non basta mai da solo (OpenAI fattura in dollari, l'autofattura è in euro).
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional

TIPI_ESTERI = ("TD16", "TD17", "TD18", "TD19")
MAX_PAGINE = 10
MAX_PROFONDITA_ZIP = 2
SEPARATORI = r"[ \t\xa0\u2009\u202f\x00-]"      # tra due gruppi di cifre (OpenAI ha un carattere nullo)

MESI = {
    "gen": 1, "gennaio": 1, "feb": 2, "febbraio": 2, "mar": 3, "marzo": 3, "apr": 4, "aprile": 4, "mag": 5,
    "maggio": 5, "giu": 6, "giugno": 6, "lug": 7, "luglio": 7, "ago": 8, "agosto": 8, "set": 9, "sett": 9,
    "settembre": 9, "ott": 10, "ottobre": 10, "nov": 11, "novembre": 11, "dic": 12, "dicembre": 12,
    "jan": 1, "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "november": 11, "dec": 12, "december": 12,
}
_MESE = "|".join(sorted(MESI, key=len, reverse=True))
RE_DATA_NUM = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
RE_DATA_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
RE_DATA_GMA = re.compile(rf"\b(\d{{1,2}})\.?\s+({_MESE})\.?,?\s+(\d{{4}})\b", re.I)       # 31 ott 2026
RE_DATA_MGA = re.compile(rf"\b({_MESE})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I)          # October 10, 2026
RE_IMPORTO_IT = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})(?![\d,])")
RE_IMPORTO_EN = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})(?![\d.])")


@dataclass
class LetturaPdf:
    date: set = field(default_factory=set)
    cifre: list = field(default_factory=list)        # codici del testo (maiuscolo), v. docstring del modulo
    importi: set = field(default_factory=set)        # Decimal


def file_pdf(contenuto: bytes, nome: str, profondita: int = 0) -> tuple:
    """([(nome, bytes)] dei PDF, [nomi ignorati]) da un PDF o da uno ZIP (anche annidato, es. cartella di Drive)."""
    if contenuto[:5] == b"%PDF-":
        return [(nome, contenuto)], []
    if profondita <= MAX_PROFONDITA_ZIP and zipfile.is_zipfile(io.BytesIO(contenuto)):
        pdf, ignorati = [], []
        with zipfile.ZipFile(io.BytesIO(contenuto)) as z:
            for info in z.infolist():
                if info.is_dir() or "__MACOSX" in info.filename or info.filename.rsplit("/", 1)[-1].startswith("."):
                    continue
                p, i = file_pdf(z.read(info), info.filename.rsplit("/", 1)[-1], profondita + 1)
                pdf += p
                ignorati += i
        return pdf, ignorati
    return [], [nome]


def testo_pdf(contenuto: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(contenuto)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages[:MAX_PAGINE])


def _data(a: int, m: int, g: int) -> Optional[date]:
    try:
        return date(a, m, g)
    except ValueError:
        return None


def leggi_testo(testo: str) -> LetturaPdf:
    out = LetturaPdf()
    for g, m, a in RE_DATA_NUM.findall(testo):
        out.date.add(_data(int(a), int(m), int(g)))
    for a, m, g in RE_DATA_ISO.findall(testo):
        out.date.add(_data(int(a), int(m), int(g)))
    for g, mese, a in RE_DATA_GMA.findall(testo):
        out.date.add(_data(int(a), MESI[mese.lower()], int(g)))
    for mese, g, a in RE_DATA_MGA.findall(testo):
        out.date.add(_data(int(a), MESI[mese.lower()], int(g)))
    out.date.discard(None)
    maiuscolo = testo.upper()
    out.cifre = re.findall(r"[A-Z0-9]+", maiuscolo) + [
        re.sub(SEPARATORI, "", g) for g in re.findall(rf"\d+(?:{SEPARATORI}\d+)+", maiuscolo)]
    for intero, dec in RE_IMPORTO_IT.findall(testo):
        out.importi.add(Decimal(intero.replace(".", "") + "." + dec))
    for intero, dec in RE_IMPORTO_EN.findall(testo):
        out.importi.add(Decimal(intero.replace(",", "") + "." + dec))
    return out


def leggi_pdf(contenuto: bytes) -> LetturaPdf:
    return leggi_testo(testo_pdf(contenuto))


def coda_numero(numero: Optional[str]) -> Optional[str]:
    """Ultimo gruppo alfanumerico del numero citato dallo studio ("7-0033" → "0033", "6gnb0ohi" → "6GNB0OHI");
    None se meno di 3 caratteri o senza cifre."""
    gruppi = re.findall(r"[A-Z0-9]+", (numero or "").upper())
    if not gruppi or len(gruppi[-1]) < 3 or not re.search(r"\d", gruppi[-1]):
        return None
    return gruppi[-1]


def _data_iso(v) -> Optional[date]:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _importo(v) -> Optional[Decimal]:
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def candidate(autofatture: Iterable, lettura: LetturaPdf) -> list:
    """Autofatture (oggetti con fatture_collegate, imponibile) compatibili con il PDF, regole 1–2 del modulo."""
    out = []
    for f in autofatture:
        imponibile_ok = _importo(f.imponibile) in lettura.importi
        for c in f.fatture_collegate or []:
            coda = coda_numero(c.get("numero"))
            if not coda or not any(g.endswith(coda) for g in lettura.cifre):
                continue
            if _data_iso(c.get("data")) in lettura.date or (len(coda) >= 5 and imponibile_ok):
                out.append(f)
                break
    return out


def abbina(autofatture: Iterable, lettura: LetturaPdf) -> tuple:
    """(autofattura o None, candidate). Una sola candidata, o una sola con l'imponibile tra gli importi del PDF."""
    cand = candidate(autofatture, lettura)
    if len(cand) == 1:
        return cand[0], cand
    con_importo = [f for f in cand if _importo(f.imponibile) in lettura.importi]
    return (con_importo[0] if len(con_importo) == 1 else None), cand
