"""Attribuzione delle spese con carta ai fornitori (Tesoreria v4.47.0, passo 2 degli estratti delle carte).

Funzioni pure: ricevono spese, fatture e scelte già fatte, restituiscono a chi va ogni spesa e quale fattura paga.
Regole, in quest'ordine (la prima che trova un fornitore vince):
1. `manuale`  — scelta sulla singola spesa (piva, oppure None = "Nessun fornitore (scontrino)", oppure DA_ASSEGNARE
                = "Non è suo" dall'estratto: torna nella lista da assegnare);
2. `nome`     — nome in carta imparato (`nome_carta()` → piva o None);
3. `importo`  — una sola fattura di pari importo emessa da GIORNI_PRIMA giorni prima a GIORNI_DOPO giorni dopo la
                spesa; per gli importi tondi (multipli di 50 €) serve anche una somiglianza di nome (500 € di Google
                Ads ↔ fatture Meta da 500 €);
4. `nome_fornitore` — nome in carta uguale al nome di un solo fornitore (`forza_nome` = 2).
Senza fornitore la spesa resta "da assegnare". Con il fornitore scelto (regole 1, 2, 4) la fattura pagata è quella di
pari importo dello stesso fornitore nella stessa finestra, se ce n'è una sola.
Costi della carta (bollo, quote, commissioni) e ricariche non si attribuiscono mai.
**Scontrino**: spesa del fornitore senza fattura elettronica (farmacia, supermercato, piccoli negozi): scelto a mano
sulla spesa (True/False) o, se non scelto, dal nome in carta «di solito scontrino» quando non c'è una fattura di pari
importo dello stesso fornitore nella finestra. Una spesa con scontrino non paga fatture.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from app.services.tesoreria_abbinamento import forza_nome, normalizza_nome

REGOLE_CARTA = {"manuale": "scelto a mano", "nome": "nome in carta imparato", "importo": "fattura di pari importo",
                "nome_fornitore": "nome del fornitore"}
# scelta a mano "non è di questo fornitore": la spesa torna da assegnare e l'automatico non la riprende
DA_ASSEGNARE = ""
GIORNI_PRIMA = 3
GIORNI_DOPO = 20
TONDO = Decimal("50")

# pezzi delle descrizioni in carta che non sono il nome del negozio
RE_RUMORE = re.compile(r"\b(?:WWW|HTTPS?|COM|IT|NET|EU|IE|CO|GO|BV|LTD|INC|SRL|SPA|SAS|SNC)\b")


def nome_carta(descrizione: Optional[str]) -> str:
    """Nome del negozio da una riga di carta, stabile tra un mese e l'altro: 'GOOGLE*ADS5800572242 GO CC GOOGLE.COM'
    → 'GOOGLE GOOGLE', 'FACEBK *6CCCRBVV72 FACEBOOK.COM' → 'FACEBK FACEBOOK'. Senza cifre, sigle web e societarie."""
    testo = re.sub(r"\*\s*\w*\d\w*", " ", (descrizione or "").upper())    # codice dopo l'asterisco: *6CCCRBVV72
    testo = re.sub(r"[0-9]+", " ", testo)
    testo = re.sub(r"[*./\\_\-#:]", " ", testo)
    testo = RE_RUMORE.sub(" ", normalizza_nome(testo))
    parole = [p for p in testo.split() if len(p) >= 2]
    return " ".join(parole[:6])[:100]


@dataclass
class FatturaCandidata:
    impronta: str
    piva: str
    nome: str
    data: date
    importi: frozenset          # totale e dovuto (al netto di ritenute, imponibile delle integrazioni estere)
    numero: str = ""


@dataclass
class Attribuzione:
    piva: Optional[str]         # None = nessun fornitore (scontrino) o da assegnare (regola None)
    regola: Optional[str]       # manuale | nome | importo | nome_fornitore | None (da assegnare)
    fattura: Optional[str] = None   # impronta della fattura pagata
    scontrino: bool = False         # documentata da scontrino: nessuna fattura


def _nella_finestra(spesa_data: date, fattura_data: date) -> bool:
    return spesa_data - timedelta(days=GIORNI_PRIMA) <= fattura_data <= spesa_data + timedelta(days=GIORNI_DOPO)


def _tondo(importo: Decimal) -> bool:
    return importo % TONDO == 0


def attribuisci(spese: list, fatture: list, nomi_fornitori: dict, manuali: dict, nomi_imparati: dict,
                scontrini: Optional[dict] = None, nomi_scontrino: frozenset = frozenset()) -> dict:
    """{spesa.id: Attribuzione} per le spese di tipo 'spesa' con importo positivo (gli storni seguono la regola del
    nome o la scelta a mano, mai l'importo).
    `spese`: oggetti con id, data_operazione, descrizione, importo, tipo. `fatture`: FatturaCandidata.
    `nomi_fornitori`: {piva: ragione sociale}. `manuali`: {spesa_id: piva o None}. `nomi_imparati`: {nome_carta: piva o
    None}. Una fattura è pagata da una spesa sola: la prima in ordine di data.
    `scontrini`: {spesa_id: True/False} scelti a mano; `nomi_scontrino`: nomi in carta «di solito scontrino»."""
    scontrini = scontrini or {}
    per_importo = defaultdict(list)
    for f in fatture:
        for i in f.importi:
            per_importo[i].append(f)
    usate = set()
    out = {}

    def fattura_di(spesa, piva) -> Optional[str]:
        if piva is None or spesa.importo <= 0:
            return None
        trovate = [f for f in per_importo.get(spesa.importo, []) if f.piva == piva and f.impronta not in usate
                   and _nella_finestra(spesa.data_operazione, f.data)]
        return trovate[0].impronta if len(trovate) == 1 else None

    for s in sorted(spese, key=lambda s: (s.data_operazione, s.id)):
        if s.tipo != "spesa":
            continue
        nome = nome_carta(s.descrizione)
        if s.id in manuali:
            a = Attribuzione(None, None) if manuali[s.id] == DA_ASSEGNARE else Attribuzione(manuali[s.id], "manuale")
        elif nome in nomi_imparati:
            a = Attribuzione(nomi_imparati[nome], "nome")
        else:
            a = None
            if s.importo > 0:
                trovate = [f for f in per_importo.get(s.importo, []) if f.impronta not in usate
                           and _nella_finestra(s.data_operazione, f.data)]
                if _tondo(s.importo):
                    trovate = [f for f in trovate if forza_nome(f.nome, s.descrizione) >= 1
                               or forza_nome(f.nome, nome) >= 1]
                if len({f.piva for f in trovate}) == 1 and len(trovate) == 1:
                    a = Attribuzione(trovate[0].piva, "importo", trovate[0].impronta)
            if a is None:
                simili = [p for p, n in nomi_fornitori.items() if forza_nome(n, nome) == 2]
                a = Attribuzione(simili[0], "nome_fornitore") if len(simili) == 1 else Attribuzione(None, None)
        if a.piva and s.importo > 0 and scontrini.get(s.id) is True:
            a.scontrino, a.fattura = True, None
        elif a.fattura is None:
            a.fattura = fattura_di(s, a.piva)
            if a.fattura is None and a.piva and s.importo > 0 and scontrini.get(s.id) is None \
                    and nome in nomi_scontrino:
                a.scontrino = True
        if a.fattura:
            usate.add(a.fattura)
        out[s.id] = a
    return out
