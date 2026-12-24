"""Sotto-router Corrispettivi — Controllo RT (chiusure registratore telematico), sola lettura.

Endpoint (montati sotto /corrispettivi dall'aggregatore corrispettivi.py):
  GET    /rt-chiusure                    → lista mese con delta vs PMS
  GET    /rt-chiusure/riepilogo-stagione → somma differenze RT vs PMS sull'intera stagione
  POST   /rt-chiusure, /rt-chiusure/import-xml, /rt-chiusure/import-da-stampante e DELETE /rt-chiusure/{id}
         → 410: inserimento, import CORRISP.xml ed eliminazione si fanno in HotelOS v5 (modules/corrispettivi/rt.py)
"""
from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import richiedi_utente_attivo
from app.database import get_db
from app.models.corrispettivi import RtChiusura
from app.models.revenue import Hotel, HotelSeason
from app.routers.corrispettivi_shared import MESSAGGIO_CORRISPETTIVI_V5, STRUTTURE_HOTEL

router = APIRouter()

# RT1 = DPH + CLB (un'unica cassa fiscale), RT2 = INT
RT_STRUTTURE: dict = {
    'RT1': ['DPH', 'CLB'],
    'RT2': ['INT'],
}

# Tariffa tassa di soggiorno per persona/notte: l'importo Natura N1 (esente_n1) di un
# giorno deve essere un multiplo esatto di questa cifra, essendo tariffa × persone-notte.
# Se non lo è, quasi certamente c'è un errore di conteggio da correggere.
# RT1 è la cassa condivisa da Du Parc (2,50€) e Club Hotel (2,00€): qualunque combinazione
# di persone-notte tra i due hotel dà un totale valido, quindi il multiplo verificabile è
# solo il MCD tra le due tariffe (0,50€), non 2,50€ da sola (avrebbe dato falsi allarmi:
# es. 70,50€ = 1 persona-notte Du Parc + 34 persone-notte Club, combinazione legittima).
TARIFFA_TS_PER_PERSONA: dict = {
    'RT1': Decimal('0.50'),
    'RT2': Decimal('2.00'),
}


def _n1_non_quadra(esente_n1: Optional[Decimal], rt_code: str) -> bool:
    """True se esente_n1 non è multiplo esatto della tariffa TS per persona del RT."""
    if esente_n1 is None:
        return False
    tariffa = TARIFFA_TS_PER_PERSONA.get(rt_code)
    if not tariffa:
        return False
    return (Decimal(esente_n1) * 100) % (tariffa * 100) != 0


@router.post("/rt-chiusure")
def upsert_rt_chiusura():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.post("/rt-chiusure/import-xml")
def importa_rt_chiusura_xml():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.post("/rt-chiusure/import-da-stampante")
def importa_rt_chiusura_da_stampante():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)


@router.get("/rt-chiusure")
def lista_rt_chiusure(
    mese: int = Query(..., ge=1, le=12),
    anno: int = Query(..., ge=2020),
    db: Session = Depends(get_db),
    _utente=Depends(richiedi_utente_attivo),
):
    """Restituisce i giorni del mese con chiusure RT e il confronto vs scontrini PMS (lordi)."""
    from calendar import monthrange
    from datetime import date as date_t

    _, ultimo_giorno = monthrange(anno, mese)
    data_da = date_t(anno, mese, 1)
    data_a = date_t(anno, mese, ultimo_giorno)

    # Aggregazione scontrini PMS per data e struttura, breakdown per natura IVA.
    # Per la tassa soggiorno usiamo la COLONNA tassa_soggiorno (formato esteso) che
    # cattura sia la TS disaggregata dagli arrangiamenti sia i documenti standalone.
    # Fallback per formato base (colonna NULL): usa totale_lordo dei doc categoria='tassa_soggiorno'.
    # Per gli arrangiamenti, sottraiamo la parte TS già conteggiata nella colonna.
    rows_pms = db.execute(text("""
        SELECT
            data_documento,
            struttura_code,
            SUM(totale_lordo) FILTER (WHERE tipo = 'scontrino') AS totale,
            SUM(CASE
                WHEN tipo='scontrino' AND categoria='arrangiamenti' AND tassa_soggiorno IS NOT NULL
                    THEN totale_lordo - tassa_soggiorno
                WHEN tipo='scontrino' AND categoria='arrangiamenti'
                    THEN totale_lordo
                ELSE 0
            END) AS arr,
            SUM(totale_lordo) FILTER (WHERE tipo = 'scontrino' AND categoria = 'shop') AS shop,
            SUM(CASE
                WHEN tipo='scontrino' AND tassa_soggiorno IS NOT NULL
                    THEN tassa_soggiorno
                WHEN tipo='scontrino' AND categoria='tassa_soggiorno'
                    THEN totale_lordo
                ELSE 0
            END) AS ts,
            SUM(totale_lordo) FILTER (WHERE tipo = 'scontrino' AND categoria = 'penali') AS penali
        FROM corrispettivi_documenti
        WHERE data_documento BETWEEN :da AND :a
          AND struttura_code = ANY(:strutture)
        GROUP BY data_documento, struttura_code
    """), {'da': data_da, 'a': data_a, 'strutture': STRUTTURE_HOTEL}).fetchall()

    # Indice: data_iso → struttura_code → {totale, arr, shop, ts, penali}
    pms_idx: dict = {}
    for row in rows_pms:
        d = row.data_documento.isoformat()
        pms_idx.setdefault(d, {})[row.struttura_code] = {
            'totale': float(row.totale or 0),
            'arr':    float(row.arr or 0),
            'shop':   float(row.shop or 0),
            'ts':     float(row.ts or 0),
            'penali': float(row.penali or 0),
        }

    # Chiusure RT del mese
    rt_rows = db.query(RtChiusura).filter(
        RtChiusura.data_chiusura >= data_da,
        RtChiusura.data_chiusura <= data_a,
    ).all()

    rt_idx: dict = {}
    for r in rt_rows:
        rt_idx.setdefault(r.data_chiusura.isoformat(), {})[r.rt_code] = r

    def _pms_agg(data_iso: str, strutture: list) -> dict:
        totale = arr = shop = ts = penali = 0.0
        for s in strutture:
            v = pms_idx.get(data_iso, {}).get(s, {})
            totale += v.get('totale', 0.0)
            arr    += v.get('arr', 0.0)
            shop   += v.get('shop', 0.0)
            ts     += v.get('ts', 0.0)
            penali += v.get('penali', 0.0)
        return {'totale': totale, 'arr': arr, 'shop': shop, 'ts': ts, 'penali': penali}

    def _confronta(rt: Optional[RtChiusura], pms: dict, rt_code: str) -> dict:
        if rt is None:
            return {'rt': None, 'pms': pms, 'delta': None, 'breakdown': None}
        rt_tot = float(rt.totale_giorno)
        # Inserimenti da Menu: incassi a pagamento diretto dal software del ristorante,
        # non collegato a Welcome — mai presenti nel PMS per definizione. Si sommano al
        # lato PMS del confronto (non al lato RT, che resta il dato letto dal registro).
        menu = float(rt.menu_diretto) if rt.menu_diretto is not None else 0.0
        delta = round(rt_tot - (pms['totale'] + menu), 2)
        # Breakdown analitico solo se tutti i 4 campi natura IVA sono compilati
        breakdown = None
        if all(v is not None for v in [rt.totale_10, rt.totale_22, rt.totale_ts, rt.totale_penali]):
            breakdown = {
                '10':     {'rt': float(rt.totale_10),     'pms': pms['arr'],    'delta': round(float(rt.totale_10)     - (pms['arr'] + menu), 2)},
                '22':     {'rt': float(rt.totale_22),     'pms': pms['shop'],   'delta': round(float(rt.totale_22)     - pms['shop'],   2)},
                'ts':     {'rt': float(rt.totale_ts),     'pms': pms['ts'],     'delta': round(float(rt.totale_ts)     - pms['ts'],     2)},
                'penali': {'rt': float(rt.totale_penali), 'pms': pms['penali'], 'delta': round(float(rt.totale_penali) - pms['penali'], 2)},
            }
        return {
            'rt': {
                'id':            rt.id,
                'totale_giorno': rt_tot,
                'totale_10':     float(rt.totale_10)     if rt.totale_10     is not None else None,
                'totale_22':     float(rt.totale_22)     if rt.totale_22     is not None else None,
                'totale_ts':     float(rt.totale_ts)     if rt.totale_ts     is not None else None,
                'totale_penali': float(rt.totale_penali) if rt.totale_penali is not None else None,
                'esente_n1':     float(rt.esente_n1)     if rt.esente_n1     is not None else None,
                'n1_non_quadra': _n1_non_quadra(rt.esente_n1, rt_code),
                'imponibile_10': float(rt.imponibile_10) if rt.imponibile_10 is not None else None,
                'imposta_10':    float(rt.imposta_10)    if rt.imposta_10    is not None else None,
                'imponibile_22': float(rt.imponibile_22) if rt.imponibile_22 is not None else None,
                'imposta_22':    float(rt.imposta_22)    if rt.imposta_22    is not None else None,
                'menu_diretto':  float(rt.menu_diretto)  if rt.menu_diretto  is not None else None,
                'note':          rt.note,
            },
            'pms': pms,
            'delta': delta,
            'breakdown': breakdown,
        }

    giorni = []
    for g in range(1, ultimo_giorno + 1):
        d = date_t(anno, mese, g)
        d_iso = d.isoformat()
        pms1 = _pms_agg(d_iso, RT_STRUTTURE['RT1'])
        pms2 = _pms_agg(d_iso, RT_STRUTTURE['RT2'])
        rt1 = rt_idx.get(d_iso, {}).get('RT1')
        rt2 = rt_idx.get(d_iso, {}).get('RT2')
        # Includi il giorno solo se c'è almeno un dato (PMS o RT)
        if pms1['totale'] == 0 and pms2['totale'] == 0 and not rt1 and not rt2:
            continue
        giorni.append({
            'data': d_iso,
            'rt1': _confronta(rt1, pms1, 'RT1'),
            'rt2': _confronta(rt2, pms2, 'RT2'),
        })

    n_differenze = sum(
        1 for g in giorni
        if (g['rt1']['delta'] is not None and abs(g['rt1']['delta']) > 0.01)
        or (g['rt2']['delta'] is not None and abs(g['rt2']['delta']) > 0.01)
    )

    return {'mese': mese, 'anno': anno, 'giorni': giorni, 'n_differenze': n_differenze}


def _range_stagione(strutture: list, anno: int, db: Session) -> Optional[Tuple[date, date]]:
    """Range più ampio tra le stagioni degli hotel del gruppo RT (es. RT1 = DPH+CLB con
    date di apertura diverse: usa l'apertura più anticipata e la chiusura più tardiva)."""
    stagioni = (
        db.query(HotelSeason)
        .join(Hotel, Hotel.id == HotelSeason.hotel_id)
        .filter(Hotel.code.in_(strutture), HotelSeason.season_year == anno)
        .all()
    )
    if not stagioni:
        return None
    return min(s.open_date for s in stagioni), max(s.close_date for s in stagioni)


def _somma_rt_pms(rt_code: str, da: date, a: date, db: Session) -> dict:
    """
    Somma RT vs PMS solo sui giorni in cui esiste una chiusura RT — stessa logica del
    confronto giornaliero in `lista_rt_chiusure` (dove un giorno senza RT ha delta=None,
    escluso dalla somma). Sommare il PMS su TUTTO l'intervallo di date, a prescindere
    dalla presenza della chiusura RT, include giorni "orfani" (PMS con corrispettivi ma
    nessuna chiusura RT importata) che gonfiano artificialmente la differenza — bug
    scoperto confrontando la somma stagionale con la somma dei delta mese per mese.
    """
    strutture = RT_STRUTTURE[rt_code]
    rt_rows = db.query(RtChiusura.data_chiusura, RtChiusura.totale_giorno, RtChiusura.menu_diretto).filter(
        RtChiusura.rt_code == rt_code,
        RtChiusura.data_chiusura >= da,
        RtChiusura.data_chiusura <= a,
    ).all()
    somma_rt = sum(float(r.totale_giorno) for r in rt_rows)
    somma_menu = sum(float(r.menu_diretto) for r in rt_rows if r.menu_diretto is not None)
    giorni_rt = [r.data_chiusura for r in rt_rows]

    somma_pms = 0.0
    if giorni_rt:
        somma_pms = db.execute(text("""
            SELECT SUM(totale_lordo) AS s FROM corrispettivi_documenti
            WHERE tipo = 'scontrino' AND struttura_code = ANY(:strutture)
              AND data_documento = ANY(:giorni)
        """), {'strutture': strutture, 'giorni': giorni_rt}).scalar()
        somma_pms = float(somma_pms or 0)

    return {
        'da': da.isoformat(),
        'a': a.isoformat(),
        'giorni_con_rt': len(giorni_rt),
        'somma_rt': round(somma_rt, 2),
        'somma_pms': round(somma_pms, 2),
        'somma_menu': round(somma_menu, 2),
        'somma_differenza': round(somma_rt - (somma_pms + somma_menu), 2),
    }


@router.get(
    "/rt-chiusure/riepilogo-stagione",
    dependencies=[Depends(richiedi_utente_attivo)],
)
def riepilogo_stagione_rt(
    anno: int = Query(..., ge=2020),
    db: Session = Depends(get_db),
):
    """
    Somma delle differenze RT vs PMS sull'intera stagione operativa, per RT1 e RT2.

    Serve a valutare se le differenze giornaliere (arrotondamenti, disallineamenti di
    conteggio) si compensano nel tempo (somma netta vicina a zero) oppure indicano un
    bias sistematico. Il range di date per ogni RT è quello più ampio tra le stagioni
    degli hotel che condividono quella cassa fiscale (es. RT1: da apertura Du Parc a
    chiusura Club Hotel, essendo le due stagioni sfasate).
    """
    risultato = {}
    for rt_code, strutture in RT_STRUTTURE.items():
        range_stagione = _range_stagione(strutture, anno, db)
        if range_stagione is None:
            risultato[rt_code] = None
            continue
        da, a = range_stagione
        risultato[rt_code] = _somma_rt_pms(rt_code, da, a, db)
    return {'anno': anno, **risultato}


@router.delete("/rt-chiusure/{chiusura_id}")
def elimina_rt_chiusura():
    raise HTTPException(status_code=410, detail=MESSAGGIO_CORRISPETTIVI_V5)
