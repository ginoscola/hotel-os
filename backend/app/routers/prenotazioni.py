"""Cancellazioni — import da export Welcome ("Elenco Prenotazioni" o, in formato legacy,
"PrenotazioniWeb").

Dato reale, una riga = una camera cancellata (a differenza di una stima derivata dagli
snapshot Revenue, rimossa dopo il confronto con questo dato reale — vedi CLAUDE.md).
Per "PrenotazioniWeb" limitato a quanto l'export espone (nessun ID prenotazione interno
univoco, nessuna data di cancellazione — vedi models/prenotazioni.py).
"""

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from app.auth import richiedi_admin, richiedi_utente_attivo
from app.database import get_db
from app.models.prenotazioni import PrenotazioneCancellata, PrenotazioneCancellataImport, PrenotazioneEsclusa
from app.utils.locale_it import MESI_IT

router = APIRouter(prefix="/prenotazioni-cancellate", tags=["prenotazioni-cancellate"])

# Import Welcome, correzioni ed eliminazioni delle prenotazioni, ripristino delle escluse e dati di test sono passati a
# HotelOS v5 il 24/12/2026 (un modulo, un proprietario): rispondono 410 con il rimando, le letture restano.
# La logica è in v5 (`app/modules/forecast/prenotazioni.py`, parser copiato in `parser.py`).
URL_PRENOTAZIONI_V5 = "https://hotelos5.kmdimare-hub.com/m/forecast/import"
MESSAGGIO_PRENOTAZIONI_V5 = f"L'import Welcome e le correzioni delle prenotazioni si fanno in HotelOS v5: {URL_PRENOTAZIONI_V5}"

# La stagione operativa va maggio-settembre (vedi hotel_seasons): le prenotazioni fatte a
# ottobre/novembre/dicembre sono quasi sempre per la stagione SUCCESSIVA (chi prenota con largo
# anticipo), non un residuo della stagione appena finita. I grafici "per mese di prenotazione"
# vanno quindi letti come anno commerciale ott→set, non come anno solare gen→dic.
_MESI_ORDINE_COMMERCIALE = [10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9]


def _fmt_import(imp: PrenotazioneCancellataImport) -> dict:
    return {
        "id": imp.id,
        "nome_file": imp.nome_file,
        "mese": imp.mese,
        "anno": imp.anno,
        "mese_label": MESI_IT[imp.mese - 1] if imp.mese else "Intera stagione",
        "tipo": imp.tipo,
        "tipo_label": "Disdette" if imp.tipo == "disdetta" else "Prenotazioni non disdette",
        "n_righe_totali": imp.n_righe_totali,
        "n_righe_valide": imp.n_righe_valide,
        "n_righe_fuori_mese": imp.n_righe_fuori_mese,
        "is_test": imp.is_test,
        "created_at": imp.created_at.date().isoformat() if imp.created_at else None,
    }


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

@router.post("/import")
def importa_csv():
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)


@router.get("/import/storico", dependencies=[Depends(richiedi_utente_attivo)])
def storico_import(is_test: bool = Query(False), db: Session = Depends(get_db)):
    imports = (
        db.query(PrenotazioneCancellataImport)
        .filter(PrenotazioneCancellataImport.is_test == is_test)
        .order_by(PrenotazioneCancellataImport.created_at.desc())
        .all()
    )
    return [_fmt_import(i) for i in imports]


@router.delete("/import/{import_id}", dependencies=[Depends(richiedi_admin)])
def elimina_import(import_id: int):
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _applica_filtri(query, hotel_code, canali, prenotazione_da, prenotazione_a, arrivo_da, arrivo_a, is_test, cancellata=True):
    query = query.filter(PrenotazioneCancellata.is_test == is_test)
    if cancellata is not None:
        query = query.filter(PrenotazioneCancellata.cancellata == cancellata)
    if hotel_code and hotel_code.lower() != "all":
        query = query.filter(PrenotazioneCancellata.hotel_code == hotel_code.upper())
    if canali:
        query = query.filter(PrenotazioneCancellata.canale.in_(canali))
    if prenotazione_da:
        query = query.filter(PrenotazioneCancellata.data_prenotazione >= prenotazione_da)
    if prenotazione_a:
        query = query.filter(PrenotazioneCancellata.data_prenotazione <= prenotazione_a)
    if arrivo_da:
        query = query.filter(PrenotazioneCancellata.arrivo >= arrivo_da)
    if arrivo_a:
        query = query.filter(PrenotazioneCancellata.arrivo <= arrivo_a)
    return query


def _parse_canali(canali: Optional[str]) -> Optional[list]:
    """'Booking.com,Sito Diretto' -> ['Booking.com', 'Sito Diretto'] — stringa comma-separated
    invece di un query param ripetuto, per non dipendere da come axios serializza gli array."""
    if not canali:
        return None
    valori = [c.strip() for c in canali.split(",") if c.strip()]
    return valori or None


def _applica_ricerca(query, q: Optional[str]):
    """Ricerca libera su tutti i campi mostrati in tabella — testuali via ILIKE diretto,
    numerici/data castati a testo per poter cercare anche importi ("540") o date ("2026-07")."""
    if not q:
        return query
    pattern = f"%{q}%"
    campi = [
        PrenotazioneCancellata.hotel_code,
        PrenotazioneCancellata.canale,
        PrenotazioneCancellata.canale_vendita,
        PrenotazioneCancellata.codice_ota,
        PrenotazioneCancellata.numero_prenotazione,
        PrenotazioneCancellata.cliente,
        PrenotazioneCancellata.email,
        PrenotazioneCancellata.tipo_camera,
        PrenotazioneCancellata.trattamento,
        PrenotazioneCancellata.mercato,
        cast(PrenotazioneCancellata.importo, String),
        cast(PrenotazioneCancellata.pax, String),
        cast(PrenotazioneCancellata.notti, String),
        cast(PrenotazioneCancellata.data_prenotazione, String),
        cast(PrenotazioneCancellata.arrivo, String),
        cast(PrenotazioneCancellata.partenza, String),
        cast(PrenotazioneCancellata.data_cancellazione, String),
        cast(PrenotazioneCancellata.dati_grezzi, String),
    ]
    return query.filter(or_(*(c.ilike(pattern) for c in campi)))


_COLONNE_ORDINABILI = {
    "hotel_code": PrenotazioneCancellata.hotel_code,
    "canale": PrenotazioneCancellata.canale,
    "numero_prenotazione": PrenotazioneCancellata.numero_prenotazione,
    "data_prenotazione": PrenotazioneCancellata.data_prenotazione,
    "data_cancellazione": PrenotazioneCancellata.data_cancellazione,
    "arrivo": PrenotazioneCancellata.arrivo,
    "partenza": PrenotazioneCancellata.partenza,
    "cliente": PrenotazioneCancellata.cliente,
    "tipo_camera": PrenotazioneCancellata.tipo_camera,
    "importo": PrenotazioneCancellata.importo,
}


def _fmt_riga(r: PrenotazioneCancellata) -> dict:
    return {
        "id": r.id,
        "hotel_code": r.hotel_code,
        "canale": r.canale,
        "canale_vendita": r.canale_vendita,
        "codice_ota": r.codice_ota,
        "numero_prenotazione": r.numero_prenotazione,
        "data_cancellazione": r.data_cancellazione.isoformat() if r.data_cancellazione else None,
        "data_rilevata": r.data_rilevata.isoformat(),
        "data_prenotazione": r.data_prenotazione.isoformat(),
        "arrivo": r.arrivo.isoformat(),
        "partenza": r.partenza.isoformat(),
        "notti": r.notti,
        "pax": r.pax,
        "cliente": r.cliente,
        "email": r.email,
        "tipo_camera": r.tipo_camera,
        "trattamento": r.trattamento,
        "mercato": r.mercato,
        "importo": r.importo,
        "modificato_manualmente": r.modificato_manualmente,
        "dati_grezzi": r.dati_grezzi,
        "cancellata": r.cancellata,
    }


@router.get("/report", dependencies=[Depends(richiedi_utente_attivo)])
def report(
    anno: int = Query(...),
    hotel_code: str = Query(default="all"),
    canali: Optional[str] = Query(default=None, description="Canali separati da virgola"),
    arrivo_da: Optional[date] = Query(default=None),
    arrivo_a: Optional[date] = Query(default=None),
    prenotazione_da: Optional[date] = Query(default=None),
    prenotazione_a: Optional[date] = Query(default=None),
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
):
    """Aggregati per mese di prenotazione, per hotel e per canale."""
    base = db.query(PrenotazioneCancellata).filter(
        func.extract("year", PrenotazioneCancellata.arrivo) == anno
    )
    base = _applica_filtri(base, hotel_code, _parse_canali(canali), prenotazione_da, prenotazione_a, arrivo_da, arrivo_a, is_test)
    righe = base.all()

    per_mese = {m: {"n": 0, "importo": 0.0} for m in range(1, 13)}
    per_mese_arrivo = {m: {"n": 0, "importo": 0.0} for m in range(1, 13)}
    per_hotel: dict = {}
    per_canale: dict = {}

    # Range giornaliero costruito sull'effettivo minimo/massimo tra le righe filtrate (non su
    # tutto l'anno solare): così restringere i filtri data (arrivo/prenotazione) restringe da sé
    # anche la vista "Giornaliero", coerente con l'idea di poter analizzare periodi più brevi
    # senza dover introdurre un filtro separato solo per il grafico.
    per_giorno = {}
    if righe:
        date_pren = [r.data_prenotazione for r in righe]
        d, fine = min(date_pren), max(date_pren)
        while d <= fine:
            per_giorno[d] = {"n": 0, "importo": 0.0}
            d += timedelta(days=1)
    per_giorno_arrivo = {}
    if righe:
        date_arr = [r.arrivo for r in righe]
        d, fine = min(date_arr), max(date_arr)
        while d <= fine:
            per_giorno_arrivo[d] = {"n": 0, "importo": 0.0}
            d += timedelta(days=1)

    for r in righe:
        m = r.data_prenotazione.month
        per_mese[m]["n"] += 1
        per_mese[m]["importo"] += r.importo

        ma = r.arrivo.month
        per_mese_arrivo[ma]["n"] += 1
        per_mese_arrivo[ma]["importo"] += r.importo

        per_giorno[r.data_prenotazione]["n"] += 1
        per_giorno[r.data_prenotazione]["importo"] += r.importo

        per_giorno_arrivo[r.arrivo]["n"] += 1
        per_giorno_arrivo[r.arrivo]["importo"] += r.importo

        per_hotel.setdefault(r.hotel_code, {"n": 0, "importo": 0.0})
        per_hotel[r.hotel_code]["n"] += 1
        per_hotel[r.hotel_code]["importo"] += r.importo

        per_canale.setdefault(r.canale, {"n": 0, "importo": 0.0})
        per_canale[r.canale]["n"] += 1
        per_canale[r.canale]["importo"] += r.importo

    return {
        "anno": anno,
        "hotel_code": hotel_code,
        "totale_n": len(righe),
        "totale_importo": round(sum(r.importo for r in righe), 2),
        "per_mese": [
            {"mese": m, "mese_label": MESI_IT[m - 1], "n": per_mese[m]["n"], "importo": round(per_mese[m]["importo"], 2)}
            for m in _MESI_ORDINE_COMMERCIALE
        ],
        "per_mese_arrivo": [
            {"mese": m, "mese_label": MESI_IT[m - 1], "n": per_mese_arrivo[m]["n"], "importo": round(per_mese_arrivo[m]["importo"], 2)}
            for m in _MESI_ORDINE_COMMERCIALE
        ],
        "per_giorno": [
            {"data": d.isoformat(), "n": v["n"], "importo": round(v["importo"], 2)}
            for d, v in sorted(per_giorno.items())
        ],
        "per_giorno_arrivo": [
            {"data": d.isoformat(), "n": v["n"], "importo": round(v["importo"], 2)}
            for d, v in sorted(per_giorno_arrivo.items())
        ],
        "per_hotel": [
            {"hotel_code": h, "n": d["n"], "importo": round(d["importo"], 2)}
            for h, d in per_hotel.items()
        ],
        "per_canale": [
            {"canale": c, "n": d["n"], "importo": round(d["importo"], 2)}
            for c, d in sorted(per_canale.items(), key=lambda x: -x[1]["importo"])
        ],
    }


def _tasso_dict(totale_n: int, cancellate_n: int, totale_imp: float, cancellate_imp: float) -> dict:
    return {
        "totale_prenotato": totale_n,
        "totale_cancellato": cancellate_n,
        "tasso_pct": round(cancellate_n / totale_n * 100, 1) if totale_n else None,
        "totale_prenotato_importo": round(totale_imp, 2),
        "totale_cancellato_importo": round(cancellate_imp, 2),
        "tasso_importo_pct": round(cancellate_imp / totale_imp * 100, 1) if totale_imp else None,
    }


@router.get("/tasso-cancellazione", dependencies=[Depends(richiedi_utente_attivo)])
def tasso_cancellazione(
    anno: int = Query(...),
    hotel_code: str = Query(default="all"),
    canali: Optional[str] = Query(default=None, description="Canali separati da virgola"),
    arrivo_da: Optional[date] = Query(default=None),
    arrivo_a: Optional[date] = Query(default=None),
    prenotazione_da: Optional[date] = Query(default=None),
    prenotazione_a: Optional[date] = Query(default=None),
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
):
    """% di prenotazioni cancellate per mese/giorno di prenotazione, su numero o su importo —
    richiede sia l'import 'disdetta' sia 'non_disdetta' per quel periodo: senza il secondo il
    denominatore (totale prenotato) è incompleto e il tasso risulterebbe artificialmente vicino
    al 100%. Stessi due assi (Mensile/Giornaliero, Prenotazioni/Fatturato) degli altri due grafici
    della tab, calcolati qui nello stesso giro sui dati per evitare una seconda query."""
    base = db.query(PrenotazioneCancellata).filter(
        func.extract("year", PrenotazioneCancellata.arrivo) == anno
    )
    base = _applica_filtri(
        base, hotel_code, _parse_canali(canali), prenotazione_da, prenotazione_a, arrivo_da, arrivo_a,
        is_test, cancellata=None,
    )
    righe = base.all()

    per_mese = {m: {"totale": 0, "cancellate": 0, "totale_imp": 0.0, "cancellate_imp": 0.0} for m in range(1, 13)}
    per_canale: dict = {}

    per_giorno = {}
    if righe:
        date_pren = [r.data_prenotazione for r in righe]
        d, fine = min(date_pren), max(date_pren)
        while d <= fine:
            per_giorno[d] = {"totale": 0, "cancellate": 0, "totale_imp": 0.0, "cancellate_imp": 0.0}
            d += timedelta(days=1)

    for r in righe:
        m = r.data_prenotazione.month
        per_mese[m]["totale"] += 1
        per_mese[m]["totale_imp"] += r.importo
        per_giorno[r.data_prenotazione]["totale"] += 1
        per_giorno[r.data_prenotazione]["totale_imp"] += r.importo
        if r.cancellata:
            per_mese[m]["cancellate"] += 1
            per_mese[m]["cancellate_imp"] += r.importo
            per_giorno[r.data_prenotazione]["cancellate"] += 1
            per_giorno[r.data_prenotazione]["cancellate_imp"] += r.importo

        per_canale.setdefault(r.canale, {"totale": 0, "cancellate": 0, "totale_imp": 0.0, "cancellate_imp": 0.0})
        per_canale[r.canale]["totale"] += 1
        per_canale[r.canale]["totale_imp"] += r.importo
        if r.cancellata:
            per_canale[r.canale]["cancellate"] += 1
            per_canale[r.canale]["cancellate_imp"] += r.importo

    totale_imp = sum(r.importo for r in righe)
    cancellato_imp = sum(r.importo for r in righe if r.cancellata)

    return {
        "anno": anno,
        "hotel_code": hotel_code,
        **_tasso_dict(len(righe), sum(1 for r in righe if r.cancellata), totale_imp, cancellato_imp),
        "per_mese": [
            {"mese": m, "mese_label": MESI_IT[m - 1], **_tasso_dict(
                per_mese[m]["totale"], per_mese[m]["cancellate"], per_mese[m]["totale_imp"], per_mese[m]["cancellate_imp"],
            )}
            for m in _MESI_ORDINE_COMMERCIALE
        ],
        "per_giorno": [
            {"data": d.isoformat(), **_tasso_dict(v["totale"], v["cancellate"], v["totale_imp"], v["cancellate_imp"])}
            for d, v in sorted(per_giorno.items())
        ],
        "per_canale": [
            {"canale": c, **_tasso_dict(v["totale"], v["cancellate"], v["totale_imp"], v["cancellate_imp"])}
            for c, v in per_canale.items()
        ],
    }


@router.get("/canali", dependencies=[Depends(richiedi_utente_attivo)])
def lista_canali(
    anno: int = Query(...),
    hotel_code: str = Query(default="all"),
    arrivo_da: Optional[date] = Query(default=None),
    arrivo_a: Optional[date] = Query(default=None),
    prenotazione_da: Optional[date] = Query(default=None),
    prenotazione_a: Optional[date] = Query(default=None),
    is_test: bool = Query(False),
    db: Session = Depends(get_db),
):
    """Elenco canali distinti per popolare le checkbox di filtro — NON filtrato per canale
    (altrimenti la lista si restringerebbe da sola man mano che se ne selezionano)."""
    query = db.query(PrenotazioneCancellata.canale).filter(
        func.extract("year", PrenotazioneCancellata.arrivo) == anno
    )
    query = _applica_filtri(query, hotel_code, None, prenotazione_da, prenotazione_a, arrivo_da, arrivo_a, is_test)
    canali = sorted({c for (c,) in query.distinct().all()})
    return {"canali": canali}


@router.get("/", dependencies=[Depends(richiedi_utente_attivo)])
def lista_righe(
    anno: int = Query(...),
    hotel_code: str = Query(default="all"),
    canali: Optional[str] = Query(default=None, description="Canali separati da virgola"),
    arrivo_da: Optional[date] = Query(default=None),
    arrivo_a: Optional[date] = Query(default=None),
    prenotazione_da: Optional[date] = Query(default=None),
    prenotazione_a: Optional[date] = Query(default=None),
    q: Optional[str] = Query(default=None, description="Ricerca libera su tutti i campi della tabella"),
    ordina_per: str = Query(default="data_prenotazione", description="Colonna di ordinamento (click intestazione)"),
    direzione: str = Query(default="desc", pattern="^(asc|desc)$"),
    is_test: bool = Query(False),
    pagina: int = Query(1, ge=1),
    per_pagina: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = db.query(PrenotazioneCancellata).filter(
        func.extract("year", PrenotazioneCancellata.arrivo) == anno
    )
    query = _applica_filtri(query, hotel_code, _parse_canali(canali), prenotazione_da, prenotazione_a, arrivo_da, arrivo_a, is_test)
    query = _applica_ricerca(query, q)
    totale = query.count()
    colonna = _COLONNE_ORDINABILI.get(ordina_per, PrenotazioneCancellata.data_prenotazione)
    ordinamento = colonna.asc() if direzione == "asc" else colonna.desc()
    righe = (
        query.order_by(ordinamento)
        .offset((pagina - 1) * per_pagina)
        .limit(per_pagina)
        .all()
    )
    return {
        "totale": totale,
        "pagina": pagina,
        "per_pagina": per_pagina,
        "righe": [_fmt_riga(r) for r in righe],
    }


@router.put("/{riga_id}", dependencies=[Depends(richiedi_admin)])
def modifica_riga(riga_id: int):
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)


@router.delete("/{riga_id}")
def elimina_riga(riga_id: int):
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)


@router.get("/escluse", dependencies=[Depends(richiedi_admin)])
def elenco_escluse(is_test: bool = Query(False), db: Session = Depends(get_db)):
    righe = (db.query(PrenotazioneEsclusa).filter(PrenotazioneEsclusa.is_test == is_test)
             .order_by(PrenotazioneEsclusa.created_at.desc(), PrenotazioneEsclusa.id.desc()).all())
    return [{
        "id": e.id, "hotel_code": e.hotel_code, "numero_prenotazione": e.numero_prenotazione,
        "tipo_camera": e.tipo_camera, "cliente": e.cliente, "canale": e.canale,
        "arrivo": e.arrivo.isoformat() if e.arrivo else None, "importo": e.importo,
        "created_at": e.created_at.date().isoformat() if e.created_at else None,
    } for e in righe]


@router.delete("/escluse/{esclusa_id}", dependencies=[Depends(richiedi_admin)])
def ripristina_esclusa(esclusa_id: int):
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)


# ---------------------------------------------------------------------------
# Admin — dati di test
# ---------------------------------------------------------------------------

@router.get("/admin/test-stats", dependencies=[Depends(richiedi_admin)])
def test_stats(db: Session = Depends(get_db)):
    n_import = db.query(PrenotazioneCancellataImport).filter(
        PrenotazioneCancellataImport.is_test == True  # noqa: E712
    ).count()
    n_righe = db.query(PrenotazioneCancellata).filter(
        PrenotazioneCancellata.is_test == True  # noqa: E712
    ).count()
    return {"imports": n_import, "righe": n_righe}


@router.delete("/admin/test-data", dependencies=[Depends(richiedi_admin)])
def elimina_test_data():
    raise HTTPException(status_code=410, detail=MESSAGGIO_PRENOTAZIONI_V5)
