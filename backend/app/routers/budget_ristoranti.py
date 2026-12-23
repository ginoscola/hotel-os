"""Budget dei ristoranti Mare Mosso (clienti esterni) e Buona Onda.

Prefix separato da /budget per non collidere con le rotte /budget/{hotel_code}/{season_year}.

Endpoint:
  GET  /budget-ristoranti/{anno}?version=              → settimane, mesi contabili, totali
  PUT  /budget-ristoranti/{anno}/{week_start}, POST /budget-ristoranti/{anno}/precompila → 410: le scritture
                                                         sono passate a HotelOS v5 il 23/12/2026
  GET  /budget-ristoranti/{anno}/export?formato=       → xlsx|csv|pdf
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import get_db
from app.routers.budget import MESSAGGIO_BUDGET_V5
from app.routers.corrispettivi_documenti import _risposta_tabella
from app.routers.tesoreria_shared import cella_data, cella_importo
from app.services.budget_ristoranti import RISTORANTI, riepilogo
from app.utils.locale_it import MESI_IT


router = APIRouter(prefix="/budget-ristoranti", tags=["budget"])



@router.get("/{anno}")
def get_riepilogo(
    anno: int,
    version: str = Query('v1'),
    db: Session = Depends(get_db),
    _=Depends(richiedi_utente_attivo),
):
    return riepilogo(anno, version, db)


@router.put("/{anno}/{week_start}")
def salva_settimana(anno: int, week_start: date, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.post("/{anno}/precompila")
def precompila(anno: int, _=Depends(richiedi_admin)):
    raise HTTPException(status_code=410, detail=MESSAGGIO_BUDGET_V5)


@router.get("/{anno}/export")
def export(
    anno: int,
    version: str = Query('v1'),
    formato: str = Query('xlsx', pattern='^(xlsx|csv|pdf)$'),
    db: Session = Depends(get_db),
    _=Depends(richiedi_utente_attivo),
):
    dati = riepilogo(anno, version, db)
    intestazioni = ["Settimana", "Mese"]
    for nome in RISTORANTI.values():
        intestazioni += [f"{nome} budget", f"{nome} consuntivo", f"{nome} scostamento"]
    intestazioni += ["Totale budget", "Totale consuntivo"]

    def e(v):
        return cella_importo(v, formato)

    righe = []
    for s in dati['settimane']:
        riga = [cella_data(date.fromisoformat(s['week_start'])), MESI_IT[s['mese'] - 1]]  # MESI_IT parte da gennaio = 0
        for c in RISTORANTI:
            riga += [e(s[c]['budget']), e(s[c]['consuntivo']), e(s[c]['scostamento'])]
        celle = [s[c] for c in RISTORANTI]
        riga += [e(sum(x['budget'] or 0 for x in celle)), e(sum(x['consuntivo'] or 0 for x in celle))]
        righe.append(riga)
    riga = ["TOTALE", ""]
    for c in RISTORANTI:
        t = dati['totali'][c]
        riga += [e(t['budget']), e(t['consuntivo']), e(t['scostamento'])]
    t = dati['totali']['totale']
    righe.append(riga + [e(t['budget']), e(t['consuntivo'])])

    titolo = f"Budget ristoranti {anno} — versione {version} (IVA inclusa)"
    return _risposta_tabella(formato, f"Budget_ristoranti_{anno}_{version}", titolo, intestazioni, righe,
                             [10, 9, 10, 10, 10, 10, 10, 10, 10, 10], tuple(range(2, 10)))
