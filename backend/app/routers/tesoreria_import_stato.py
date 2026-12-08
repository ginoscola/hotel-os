"""Cash Flow — riga di stato in cima a "Import e saldi" (v4.58.0): per ogni import ricorrente l'ultimo dato caricato e
lo stato dell'attività ricorrente corrispondente (in ritardo / da fare / fatta), calcolato dalle Attività
(`routers/attivita._con_ritardi`, mai riscritto qui). La sezione dice dove si apre la voce nella pagina.

GET /import-stato → [{codice, titolo, sezione, stato, scadenza, ultimo, ultimo_testo}]
"""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tesoreria import (
    TesoreriaCartaImport, TesoreriaConto, TesoreriaFatturaPdf, TesoreriaFattureImport, TesoreriaImport, TesoreriaScadImport,
)
from app.routers.attivita import _con_ritardi
from app.routers.tesoreria_shared import puo_vedere

router = APIRouter()

# codice attività → (sezione della pagina, etichetta breve)
VOCI = {
    "banca": ("banca", "Banca"),
    "amex": ("carte", "Amex"),
    "bcc": ("carte", "Carta BCC"),
    "tasca": ("carte", "TASCA"),
    "fatture_ade": ("fatture", "Fatture AdE"),
    "pdf_esteri": ("fatture", "PDF esteri"),
    "passcom": ("passcom", "Passcom"),
}
CARTE = {"amex": "AMEX", "bcc": "CARTA_BCC", "tasca": "TASCA"}


def _ultimi(db: Session) -> dict:
    """{codice: (data, testo)} dell'ultimo dato caricato per ogni import."""
    def data(v) -> Optional[date]:
        return v.date() if hasattr(v, "date") and callable(v.date) else v
    out = {
        "banca": (db.query(func.max(TesoreriaImport.data_a)).scalar(), "movimenti fino al"),
        "fatture_ade": (db.query(func.max(TesoreriaFattureImport.ricezione_a)).scalar(), "ricevute fino al"),
        "pdf_esteri": (data(db.query(func.max(TesoreriaFatturaPdf.created_at)).scalar()), "ultimo caricato il"),
        "passcom": (db.query(func.max(TesoreriaScadImport.data_fotografia)).scalar(), "fotografia del"),
    }
    for codice, conto in CARTE.items():
        out[codice] = (db.query(func.max(TesoreriaCartaImport.periodo_a)).join(TesoreriaConto)
                       .filter(TesoreriaConto.codice == conto).scalar(), "estratto fino al")
    return out


@router.get("/import-stato")
def stato_import(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    oggi = date.today()
    corrente, ritardi = _con_ritardi(db, (oggi.year, oggi.month), oggi)
    voci_mese = [v for s in corrente for v in s["voci"]]
    ultimi = _ultimi(db)
    out = []
    for codice, (sezione, etichetta) in VOCI.items():
        mese = [v for v in voci_mese if v["codice"] == codice]
        in_ritardo = [v for v in ritardi if v["codice"] == codice]
        if not mese and not in_ritardo:
            continue                    # attività spenta in Admin o non prevista in questo mese
        if in_ritardo:
            stato, scadenza = "in_ritardo", min(v["scadenza"] for v in in_ritardo)
        else:
            aperte = [v for v in mese if v["stato"] != "fatta"]
            stato = "da_fare" if aperte else "fatta"
            scadenza = min(v["scadenza"] for v in aperte) if aperte else max(v["scadenza"] for v in mese)
        ultimo, testo = ultimi.get(codice, (None, ""))
        out.append({"codice": codice, "titolo": etichetta, "sezione": sezione, "stato": stato,
                    "scadenza": scadenza.isoformat(), "ultimo": ultimo.isoformat() if ultimo else None,
                    "ultimo_testo": testo})
    return out
