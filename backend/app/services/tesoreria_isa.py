"""ISA (ex studi di settore, alberghi): calcoli puri della rilevazione dati che lo studio chiede a fine stagione,
un modulo per struttura (solo albergo: Mare Mosso e Buona Onda esclusi).

Fonti (lette dal router): camere = stagione, posti letto = camere attive, presenze e giorni = Revenue notte per notte,
tassa di soggiorno = versamenti in banca di competenza della stagione, vendite = prenotazioni Welcome per canale.
Presenze gratuite e bambini con sconto ≥ 50% non sono nei dati: solo a mano.
"""

import re
from datetime import date, timedelta
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Iterable, Optional

# Voci del modulo, nell'ordine del modulo dello studio. `auto`: calcolata (il valore a mano la sostituisce).
VOCI = [
    {"codice": "camere", "etichetta": "Numero camere come da licenza", "auto": True, "tipo": "intero"},
    {"codice": "posti_letto", "etichetta": "Numero posti letto come da licenza", "auto": True, "tipo": "intero"},
    {"codice": "presenze", "etichetta": "Numero presenze", "auto": True, "tipo": "intero"},
    {"codice": "presenze_gratuite", "etichetta": "Presenze gratuite", "auto": False, "tipo": "intero"},
    {"codice": "presenze_bambini", "etichetta": "Presenze bambini con sconto maggiore o uguale al 50%", "auto": False,
     "tipo": "intero"},
    {"codice": "giorni_apertura", "etichetta": "Giorni di apertura totali", "auto": True, "tipo": "intero"},
    {"codice": "giorni_senza_presenze", "etichetta": "Giorni di apertura senza presenze", "auto": True, "tipo": "intero"},
    {"codice": "tassa_soggiorno", "etichetta": "Importo della tassa di soggiorno pagata nell'anno", "auto": True,
     "tipo": "euro"},
    {"codice": "vendita_diretta", "etichetta": "Vendita diretta a clienti finali", "auto": True, "tipo": "perc"},
    {"codice": "vendita_intermediata", "etichetta": "Vendita intermediata da agenzie", "auto": True, "tipo": "perc"},
    {"codice": "vendita_vuoto_pieno", "etichetta": "Vendita con contratti vuoto per pieno", "auto": True, "tipo": "perc"},
    {"codice": "vendita_allotment", "etichetta": "Vendita con contratti di allotment (con diritto di recesso)",
     "auto": True, "tipo": "perc"},
]
# Solo per il confronto con le presenze del gestionale: non va nel modulo
VOCE_ISTAT = "presenze_istat"
CODICI_VOCI = {v["codice"] for v in VOCI} | {VOCE_ISTAT}

GRUPPI_VENDITA = ("diretta", "intermediata", "vuoto_pieno", "allotment")
# Canale vendita Welcome → gruppo ISA (deciso con l'utente l'11/12/2026: Mr Preno è vendita diretta).
# Modificabile dalla scheda ISA (app_config `tesoreria_isa_canali`), chiave = `chiave_canale()`.
CANALI_DEFAULT = {
    "mrpreno": "diretta", "bookingengine": "diretta", "walkin": "diretta", "convenzionato": "diretta",
    "bookingcom": "intermediata", "italcamel": "intermediata", "riprotezionealtrohotel": "intermediata",
}

# Scostamento oltre il quale le presenze del gestionale e quelle ISTAT meritano un avviso
SOGLIA_ISTAT_PCT = Decimal("1")


def chiave_canale(nome: Optional[str]) -> str:
    """'Booking. com ' → 'bookingcom': Welcome scrive i canali con spazi e punti a caso."""
    return re.sub(r"[^a-z0-9]", "", (nome or "").lower())


def giorni_stagione(apertura: date, chiusura: date) -> list:
    """Giorni dall'apertura alla chiusura comprese (il giorno di chiusura conta come aperto)."""
    return [apertura + timedelta(days=i) for i in range((chiusura - apertura).days + 1)]


def conta_giorni(apertura: date, chiusura: date, pax_per_giorno: dict) -> dict:
    """Giorni aperti, giorni senza presenze (pax 0) e giorni senza dati Revenue (da controllare, non contati)."""
    giorni = giorni_stagione(apertura, chiusura)
    senza_dati = [g for g in giorni if g not in pax_per_giorno]
    return {
        "apertura": len(giorni),
        "senza_presenze": [g for g in giorni if g in pax_per_giorno and not pax_per_giorno[g]],
        "senza_dati": senza_dati,
        "presenze": sum(int(pax_per_giorno.get(g) or 0) for g in giorni),
    }


def struttura_da_causale(testo: Optional[str]) -> Optional[str]:
    """Struttura scritta nella causale di un versamento della tassa di soggiorno, se una sola."""
    t = (testo or "").lower()
    trovate = {code for code, parole in (("DPH", ("du parc", "duparc")), ("CLB", ("club",)),
                                         ("INT", ("international", "internat")))
               if any(p in t for p in parole)}
    return trovate.pop() if len(trovate) == 1 else None


def decimale(v) -> Decimal:
    """Numero da un campo del file Welcome ('16', '16,50', 16.5, None)."""
    if v is None or v == "":
        return Decimal("0")
    try:
        return Decimal(str(v).replace(",", "."))
    except ArithmeticError:
        return Decimal("0")


def vendite_per_gruppo(righe: Iterable[tuple], mappa: dict) -> dict:
    """`righe` = (canale_vendita, importo senza tassa di soggiorno). Totali per gruppo ISA e per canale;
    i canali senza gruppo restano `da_classificare` e fuori dalle percentuali."""
    per_canale: dict = {}
    for canale, importo in righe:
        nome = (canale or "").strip() or "(senza canale)"
        c = per_canale.setdefault(chiave_canale(nome), {"canale": nome, "importo": Decimal("0"), "n": 0})
        c["importo"] += importo
        c["n"] += 1
    gruppi = {g: Decimal("0") for g in GRUPPI_VENDITA}
    canali = []
    for chiave, c in sorted(per_canale.items(), key=lambda x: -x[1]["importo"]):
        gruppo = mappa.get(chiave)
        gruppo = gruppo if gruppo in GRUPPI_VENDITA else None
        if gruppo:
            gruppi[gruppo] += c["importo"]
        canali.append({**c, "chiave": chiave, "gruppo": gruppo})
    return {"gruppi": gruppi, "canali": canali,
            "da_classificare": [c["canale"] for c in canali if c["gruppo"] is None]}


def percentuali_a_100(valori: dict, decimali: int = 2) -> dict:
    """Percentuali che sommano esattamente 100 (metodo dei resti maggiori), come `percentualiA100` del frontend.
    Totale zero → tutte None."""
    totale = sum(valori.values(), Decimal("0"))
    if totale <= 0:
        return {k: None for k in valori}
    unita = Decimal(1).scaleb(-decimali)
    esatte = {k: v * 100 / totale for k, v in valori.items()}
    base = {k: (e / unita).to_integral_value(rounding=ROUND_FLOOR) * unita for k, e in esatte.items()}
    mancano = int(((Decimal(100) - sum(base.values())) / unita).to_integral_value(rounding=ROUND_HALF_UP))
    for k in sorted(esatte, key=lambda k: esatte[k] - base[k], reverse=True)[:max(mancano, 0)]:
        base[k] += unita
    return base


def scostamento_pct(gestionale: Optional[Decimal], istat: Optional[Decimal]) -> Optional[Decimal]:
    """(gestionale − ISTAT) / ISTAT in %, None se manca un dato."""
    if gestionale is None or not istat:
        return None
    return ((Decimal(gestionale) - Decimal(istat)) * 100 / Decimal(istat)).quantize(Decimal("0.1"))
