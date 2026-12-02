"""Tesoreria — riconoscimento e lettura dei documenti fiscali caricati in PDF (v4.41.0).

Documenti riconosciuti (PDF con testo, dal cassetto fiscale AdE o dalla PEC del Comune):
- dichiarazione IVA   → credito annuo VL33 (controllo: VL39 = VL33 − VL37)
- Redditi SC          → IRES dovuta RN17 (controllo: RN17 = RN9 − RN16). Il cassetto scarica un PDF per quadro:
                        gli altri quadri e il frontespizio sono riconosciuti ma non hanno dati da inserire
- IRAP                → totale imposta IR21 (controllo: impaginazione attesa del rigo e IR26 ≤ IR21)
- avviso TARI         → lettore già esistente `parse_avviso_tari()`
- quietanza F24       → data, protocollo, saldo e righe dei tributi (controllo: saldo = debiti − crediti, oppure saldo
                        0 con crediti ≥ debiti); solo archivio (v4.42.0). Il modello F24 compilato (delega senza
                        estremi del versamento) non è una ricevuta: "da verificare"
- modello F23         → data, righe codice tributo/importo (controllo: somma = totale); solo archivio

`sicuro=False` = documento non riconosciuto o lettura non certa: non si inserisce niente da HotelOS, il file resta
"da verificare" e lo elabora Claude con la skill `/documenti-fiscali`.
La `firma` è l'impronta del testo senza la riga "Data: … Ore: …" che il cassetto aggiunge a ogni scaricamento:
due scaricamenti dello stesso documento hanno file diversi ma la stessa firma (doppioni).
"""

import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

import pdfplumber

from app.services.tesoreria_parser import ErroreImportTesoreria
from app.services.tesoreria_tari_parser import parse_avviso_tari
from app.utils.locale_it import formatta_euro_it

SOGGETTO = "KM DI MARE"

_DATA_SCARICO = re.compile(r"^Data: \d{2}/\d{2}/\d{4} - Ore: .*$", re.M)
_IDENTIFICATIVO = re.compile(r"Identificativo dichiarazione:\s*(\d+)\s*-\s*\d+\s+del\s+(\d{1,2})/(\d{1,2})/(\d{4})")
_PERIODO = re.compile(r"periodo d.imposta\s+(\d{4})", re.I)
_SOGGETTO = re.compile(r"^Soggetto:\s*(.+)$", re.M)
_IMPORTO = r"(-?[\d.]*,\d{2})"


@dataclass
class DocumentoLetto:
    tipo: str                         # iva | redditi_sc | irap | tari | f24 | f23 | sconosciuto
    descrizione: str
    sicuro: bool
    firma: str
    motivo: Optional[str] = None      # perché non è sicuro
    anno_imposta: Optional[int] = None
    data_presentazione: Optional[date] = None
    quadro: Optional[str] = None      # Redditi/IRAP: quadro con i dati ('RN', 'IR') o altri quadri, 'frontespizio'
    valori: dict = field(default_factory=dict)


def _num(testo: Optional[str]) -> Optional[Decimal]:
    if testo is None:
        return None
    t = testo.replace(" ", "").replace(".", "").replace(",", ".")
    if t in ("", "."):
        return Decimal(0)
    return Decimal(t)


def _uno(regex: str, testo: str) -> Optional[str]:
    trovati = {m for m in re.findall(regex, testo)}
    return trovati.pop() if len(trovati) == 1 else None


def estrai_testo(contenuto: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(contenuto)) as pdf:
            return "\n".join(p.extract_text() or "" for p in pdf.pages)
    except Exception:
        return ""


def firma_testo(testo: str, contenuto: bytes) -> str:
    base = _DATA_SCARICO.sub("", testo).strip()
    return hashlib.sha256(base.encode() if base else contenuto).hexdigest()


def _intestazione_ade(testo: str) -> tuple:
    """(anno d'imposta, data di presentazione, motivo se manca qualcosa)."""
    m = _IDENTIFICATIVO.search(testo)
    periodo = _PERIODO.search(testo)
    presentata = date(int(m.group(4)), int(m.group(3)), int(m.group(2))) if m else None
    anno = int(periodo.group(1)) if periodo else None
    motivo = None
    if anno is None or presentata is None:
        motivo = "anno d'imposta o data di presentazione non trovati"
    soggetto = _SOGGETTO.search(testo)
    if soggetto and SOGGETTO not in soggetto.group(1).upper():
        motivo = f"documento intestato a «{soggetto.group(1).strip()}», non a KM di Mare"
    return anno, presentata, motivo


def _leggi_iva(testo: str, firma: str) -> DocumentoLetto:
    anno, presentata, motivo = _intestazione_ade(testo)
    tipo_dich = "ordinaria"
    riga = re.search(r"Correttiva nei termini[ ]*(X)?[ ]*Dichiarazione integrativa[ ]*(\S+)?[ ]*$", testo, re.M)
    if riga and riga.group(1):
        tipo_dich = "correttiva"
    elif riga and riga.group(2):
        tipo_dich = "integrativa"
    vl33, vl37, vl39 = (_num(_uno(r, testo)) for r in (
        rf"VL33 IVA A CREDITO {_IMPORTO}", rf"VL37 Credito ceduto[^\n]*? {_IMPORTO}",
        rf"VL39 TOTALE IVA A CREDITO \(VL33 - VL37\) {_IMPORTO}"))
    vl32 = _num(_uno(rf"VL32 IVA A DEBITO {_IMPORTO}", testo))
    descr = f"Dichiarazione IVA {anno + 1 if anno else '?'} (anno {anno or '?'}), {tipo_dich}" + (
        f" del {presentata.strftime('%d/%m/%Y')}" if presentata else "")
    if motivo is None and (vl33 is None or vl39 is None):
        motivo = "righi VL33/VL39 non letti"
    if motivo is None and vl39 != vl33 - (vl37 or 0):
        motivo = f"controllo non riuscito: VL39 {vl39} ≠ VL33 {vl33} − VL37 {vl37}"
    valori = {"credito_iva": str(vl33), "debito_iva": str(vl32 or 0), "tipo_dichiarazione": tipo_dich} if motivo is None else {}
    return DocumentoLetto("iva", descr, motivo is None, firma, motivo, anno, presentata, None, valori)


def _leggi_redditi(testo: str, firma: str) -> DocumentoLetto:
    anno, presentata, motivo = _intestazione_ade(testo)
    quadri = sorted(set(re.findall(r"QUADRO ([A-Z]{2})\b", testo)))
    quadro = "RN" if "RN" in quadri else (quadri[0] if quadri else "frontespizio")
    descr = (f"Redditi SC {anno + 1 if anno else '?'} (anno {anno or '?'}), quadro {', '.join(quadri)}" if quadri else
             f"Redditi SC o IRAP {anno + 1 if anno else '?'} (anno {anno or '?'}), frontespizio")
    valori = {}
    if quadro == "RN" and motivo is None:
        rn17 = _num(_uno(rf"RN17 IRES dovuta o differenza a favore del contribuente {_IMPORTO}", testo))
        rn9 = _num(_uno(rf"RN9 Imposta corrispondente al reddito imponibile {_IMPORTO}", testo))
        rn16 = _num(_uno(rf"RN16 Totale crediti e ritenute[^\n]*? {_IMPORTO}", testo))
        if rn17 is None or rn9 is None or rn16 is None:
            motivo = "righi RN9/RN16/RN17 non letti"
        elif rn17 != rn9 - rn16:
            motivo = f"controllo non riuscito: RN17 {rn17} ≠ RN9 {rn9} − RN16 {rn16} (detrazioni o crediti da verificare)"
        else:
            valori = {"ires": str(rn17)}
    return DocumentoLetto("redditi_sc", descr, motivo is None, firma, motivo, anno, presentata, quadro, valori)


def _leggi_irap(testo: str, firma: str) -> DocumentoLetto:
    anno, presentata, motivo = _intestazione_ade(testo)
    quadri = sorted(set(re.findall(r"QUADRO (I[A-Z])\b", testo)))
    quadro = "IR" if "IR" in quadri else (quadri[0] if quadri else "frontespizio")
    descr = f"IRAP {anno + 1 if anno else '?'} (anno {anno or '?'}), quadri {', '.join(quadri)}"
    valori = {}
    if quadro == "IR" and motivo is None:
        m = re.findall(r"IR21 Totale imposta ([\d.]+)\s*\n\s*determinata nei quadri ,(\d{2})", testo)
        debito = _num(_uno(r"IR26 Importo a debito ([\d.]+)", testo))
        if len(m) != 1:
            motivo = "rigo IR21 non letto con l'impaginazione attesa"
        else:
            ir21 = _num(f"{m[0][0]},{m[0][1]}")
            if debito is not None and debito > ir21:
                motivo = f"controllo non riuscito: importo a debito IR26 {debito} maggiore dell'imposta IR21 {ir21}"
            else:
                valori = {"irap": str(ir21)}
    return DocumentoLetto("irap", descr, motivo is None, firma, motivo, anno, presentata, quadro, valori)


def _cifre(spaziate: str) -> str:
    return spaziate.replace(" ", "")


def _data_cifre(spaziate: str) -> Optional[date]:
    c = _cifre(spaziate)
    try:
        return date(int(c[4:8]), int(c[2:4]), int(c[0:2]))
    except ValueError:
        return None


def _leggi_quietanza_f24(testo: str, firma: str) -> DocumentoLetto:
    prot = re.search(r"PROTOCOLLO TELEMATICO (\d+) (\d+) Saldo delega ([\d., ]+)$", testo, re.M)
    data = re.search(r"DATA DEL VERSAMENTO ((?:\d ){7}\d)\b", testo)
    intestatario = re.search(r"^DATI ANAGRAFICI (.+)$", testo, re.M)
    versato = _data_cifre(data.group(1)) if data else None
    # Il saldo è stampato con le cifre staccate: "11.517,,7 6" = 11.517,76
    saldo = _num(_cifre(prot.group(3)).replace(",,", ",")) if prot else None
    inizio, fine = testo.find("DETTAGLIO DEI TRIBUTI"), testo.rfind("Pagina")
    tributi = []
    for r in testo[inizio:fine if fine > inizio else None].splitlines() if inizio >= 0 else []:
        m = re.match(rf"^(\S+) (.*?) ?{_IMPORTO} {_IMPORTO}$", r)
        if m:
            tributi.append({"sezione": m.group(1), "estremi": m.group(2).strip(),
                            "debito": str(_num(m.group(3))), "credito": str(_num(m.group(4)))})
    debito = sum((Decimal(t["debito"]) for t in tributi), Decimal(0))
    credito = sum((Decimal(t["credito"]) for t in tributi), Decimal(0))
    motivo = None
    if prot is None or versato is None or saldo is None:
        motivo = "protocollo, data del versamento o saldo non trovati"
    elif not tributi:
        motivo = "righe dei tributi non lette"
    elif intestatario and SOGGETTO not in intestatario.group(1).upper():
        motivo = f"versamento intestato a «{intestatario.group(1).strip()}», non a KM di Mare"
    elif not (saldo == debito - credito or (saldo == 0 and credito >= debito)):
        motivo = f"controllo non riuscito: saldo {saldo} ≠ debiti {debito} − crediti {credito}"
    descr = (f"Quietanza F24 del {versato.strftime('%d/%m/%Y')}, saldo {formatta_euro_it(saldo)}"
             + (f" (compensati {formatta_euro_it(credito)})" if credito else "")) if motivo is None else (
        "Quietanza F24" + (f" del {versato.strftime('%d/%m/%Y')}" if versato else ""))
    valori = {"protocollo": prot.group(1), "progressivo": prot.group(2), "saldo": str(saldo),
              "debito": str(debito), "credito": str(credito), "tributi": tributi} if motivo is None else {}
    return DocumentoLetto("f24", descr, motivo is None, firma, motivo, versato.year if versato else None,
                          versato, None, valori)


def _leggi_f23(testo: str, firma: str) -> DocumentoLetto:
    dopo = testo[testo.find("Mod. F23"):].splitlines()
    intestatario = dopo[1].strip() if len(dopo) > 1 else ""
    tributi, totale = [], None
    for r in dopo:
        c = _cifre(r)
        m = re.match(r"^([0-9A-Z]{3}T)([\d.]+,\d{2})$", c)
        if m and totale is None:
            tributi.append({"sezione": "F23", "estremi": m.group(1), "debito": str(_num(m.group(2))), "credito": "0"})
        elif tributi and totale is None and re.match(r"^[\d.]+,\d{2}$", c):
            totale = _num(c)
    data = re.search(r"giorno mese anno\s*\n((?:\d ){7}\d) ", testo[testo.find("ESTREMI DEL VERSAMENTO"):])
    versato = _data_cifre(data.group(1)) if data else None
    somma = sum((Decimal(t["debito"]) for t in tributi), Decimal(0))
    motivo = None
    if versato is None or totale is None or not tributi:
        motivo = "data del versamento, righe dei tributi o totale non trovati"
    elif SOGGETTO not in intestatario.upper():
        motivo = f"versamento intestato a «{intestatario}», non a KM di Mare"
    elif somma != totale:
        motivo = f"controllo non riuscito: somma dei tributi {somma} ≠ totale {totale}"
    if motivo:
        return DocumentoLetto("f23", "Modello F23", False, firma, motivo, versato.year if versato else None, versato)
    codici = ", ".join(t["estremi"] for t in tributi)
    return DocumentoLetto("f23", f"F23 del {versato.strftime('%d/%m/%Y')}, {formatta_euro_it(totale)} ({codici})",
                          True, firma, None, versato.year, versato, None,
                          {"saldo": str(totale), "debito": str(totale), "credito": "0", "tributi": tributi})


def leggi_documento(contenuto: bytes) -> DocumentoLetto:
    testo = estrai_testo(contenuto)
    firma = firma_testo(testo, contenuto)
    if not testo.strip():
        return DocumentoLetto("sconosciuto", "PDF senza testo (scansione o file non leggibile)", False, firma,
                              "il PDF non contiene testo da leggere")
    if "QUIETANZA DI VERSAMENTO" in testo:
        return _leggi_quietanza_f24(testo, firma)
    if "MODELLO IVA" in testo or "VL33 IVA A CREDITO" in testo:
        return _leggi_iva(testo, firma)
    # L'IRAP ha il titolo in immagine: si riconosce dai suoi quadri (IC, IE, IR, IS…). Un frontespizio senza
    # quadri può essere della Redditi o dell'IRAP: si archivia insieme alla Redditi, non ha dati da inserire.
    if "SOCIETÀ DI CAPITALI" in testo and _IDENTIFICATIVO.search(testo):
        if re.search(r"QUADRO I[A-Z]\b", testo):
            return _leggi_irap(testo, firma)
        return _leggi_redditi(testo, firma)
    if "TARI" in testo.upper() and "Riepilogo e scadenze dei versamenti" in testo:
        try:
            a = parse_avviso_tari(contenuto)
        except ErroreImportTesoreria as e:
            return DocumentoLetto("tari", "Avviso TARI", False, firma, str(e))
        return DocumentoLetto("tari", f"Avviso TARI {a.anno} di {a.fase} n. {a.numero}", True, firma,
                              anno_imposta=a.anno, data_presentazione=a.data_avviso, quadro=a.fase,
                              valori={"numero": a.numero, "fase": a.fase, "totale": str(a.totale),
                                      "rate": [{"numero": r.numero, "scadenza": r.scadenza.isoformat(),
                                                "importo": str(r.importo)} for r in a.rate]})
    # Dopo dichiarazioni e TARI: alcuni quadri Redditi e gli avvisi TARI contengono anche il modello F24 da pagare
    if "Mod. F24" in testo:
        return DocumentoLetto("f24", "Modello F24 compilato (non la quietanza)", False, firma,
                              "è il modello F24 da pagare, non la ricevuta: scaricare dal cassetto fiscale la quietanza "
                              "di versamento; questo file si può archiviare senza dati")
    if "Mod. F23" in testo:
        return _leggi_f23(testo, firma)
    return DocumentoLetto("sconosciuto", "Documento non riconosciuto", False, firma,
                          "non è una dichiarazione IVA, Redditi SC, IRAP, un avviso TARI, una quietanza F24 o "
                          "un F23 nel formato atteso")
