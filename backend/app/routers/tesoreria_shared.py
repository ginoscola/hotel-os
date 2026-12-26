"""Costanti e helper comuni ai router del modulo Tesoreria (prefix /tesoreria).

Permessi: dipendenze per permesso di modulo (`app/permessi.py`), non `richiedi_admin` fisso —
di default solo gli admin, estendibile ad altri ruoli/utenti dal pannello Moduli.
"""

import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.models.tesoreria import TesoreriaCategoria, TesoreriaMovimento, TesoreriaRegola
from app.permessi import richiedi_permesso
from app.models.prenotazioni import PrenotazioneCancellata
from app.services.tesoreria_caparre import (
    abbina_prenotazione, indice_prenotazioni, leggi_arrivo, leggi_struttura, parole_nome, pulisci,
)
from app.services.tesoreria_classificatore import RegolaClassificazione, classifica
from app.utils.archivio import esiste, relativo, risolvi, uploads_dir
from app.utils.locale_it import formatta_euro_it

MODULO = "tesoreria"
CATEGORIA_RIPIEGO = "da_classificare"
CATEGORIA_CAPARRE = "bonifici_clienti"

# La parte Banca (conti e fidi, categorie, regole, soglie, saldi a mano, categoria e note dei movimenti) è passata a
# HotelOS v5 il 26/12/2026 (un modulo, un proprietario): quelle scritture rispondono 410 con il rimando, le letture restano.
URL_CASH_FLOW_V5 = "https://hotelos5.kmdimare-hub.com/m/tesoreria"
MESSAGGIO_BANCA_V5 = ("Conti e fidi, categorie, regole, soglie, saldi a mano, categorie e note dei movimenti si modificano in "
                      f"HotelOS v5: {URL_CASH_FLOW_V5}")


def chiuso_in_v5():
    """Risposta delle scritture passate a HotelOS v5."""
    raise HTTPException(status_code=410, detail=MESSAGGIO_BANCA_V5)


def chiudi_rotte(router, messaggio: str, rotte):
    """Registra le scritture passate a HotelOS v5, [(metodo, percorso)]: rispondono 410 con il rimando."""
    def chiusa():
        raise HTTPException(status_code=410, detail=messaggio)

    for metodo, percorso in rotte:
        router.add_api_route(percorso, chiusa, methods=[metodo], name=f"chiuso_{metodo.lower()}_{percorso}")


puo_vedere = richiedi_permesso(MODULO, "vedere")
puo_modificare = richiedi_permesso(MODULO, "modificare")
puo_importare = richiedi_permesso(MODULO, "importare")


def storage_dir() -> Path:
    """Cartella file originali. Letta a ogni chiamata (i test la ridirigono via env)."""
    return Path(os.getenv("TESORERIA_DIR") or (uploads_dir() / "tesoreria"))


def da_salvare(percorso: Path) -> str:
    """Percorso del file originale da scrivere nel DB: relativo a `storage_dir()` (app/utils/archivio.py)."""
    return relativo(percorso, storage_dir())


def file_salvato(valore: Optional[str]) -> Optional[Path]:
    """Percorso su disco di un file originale salvato nel DB (relativo, o assoluto se di prima del 22/12/2026)."""
    return risolvi(valore, storage_dir())


def esiste_file(valore: Optional[str]) -> bool:
    return esiste(valore, storage_dir())


def nome_sicuro(nome: str) -> str:
    nome = Path(nome or "file").name
    return re.sub(r"[^A-Za-z0-9._ -]", "_", nome)[:150] or "file"


def euro(valore: Optional[Decimal]) -> Optional[float]:
    """Decimal → float arrotondato al centesimo, solo per la risposta JSON."""
    return None if valore is None else round(float(valore), 2)


def id_ripiego(db: Session) -> Optional[int]:
    cat = db.query(TesoreriaCategoria.id).filter(TesoreriaCategoria.codice == CATEGORIA_RIPIEGO).first()
    return cat[0] if cat else None


def regole_attive(db: Session) -> list:
    """Regole attive in ordine di applicazione, solo su categorie attive."""
    righe = (
        db.query(TesoreriaRegola)
        .join(TesoreriaCategoria, TesoreriaCategoria.id == TesoreriaRegola.categoria_id)
        .filter(TesoreriaRegola.attiva.is_(True), TesoreriaCategoria.attivo.is_(True))
        .order_by(TesoreriaRegola.priorita, TesoreriaRegola.id)
        .all()
    )
    return [RegolaClassificazione.da_modello(r) for r in righe]


def categoria_automatica(descrizione: str, controparte: str, importo: Decimal,
                         regole: list, ripiego: Optional[int]) -> Optional[int]:
    return classifica(descrizione, controparte or "", importo, regole) or ripiego


def ricalcola_categorie(db: Session, regole: Optional[list] = None) -> dict:
    """Riapplica le regole a tutti i movimenti non classificati a mano. Non fa commit.
    Restituisce {n_controllati, n_cambiati}."""
    regole = regole_attive(db) if regole is None else regole
    ripiego = id_ripiego(db)
    n_cambiati = 0
    movimenti = db.query(TesoreriaMovimento).filter(TesoreriaMovimento.categoria_manuale.is_(False)).all()
    for m in movimenti:
        nuova = categoria_automatica(m.descrizione, m.controparte, m.importo, regole, ripiego)
        if nuova != m.categoria_id:
            m.categoria_id = nuova
            n_cambiati += 1
    db.flush()
    aggiorna_caparre(db)
    return {"n_controllati": len(movimenti), "n_cambiati": n_cambiati}


def indice_welcome(db: Session) -> dict:
    """Prenotazioni Welcome non disdette importate nel Forecast, indicizzate per parola del nome dell'ospite."""
    righe = db.query(
        PrenotazioneCancellata.cliente, PrenotazioneCancellata.arrivo, PrenotazioneCancellata.data_prenotazione,
        PrenotazioneCancellata.hotel_code, PrenotazioneCancellata.numero_prenotazione,
    ).filter(PrenotazioneCancellata.cancellata.is_(False), PrenotazioneCancellata.is_test.is_(False)).all()
    return indice_prenotazioni([(frozenset(parole_nome(c)), a, d, h, n or "") for c, a, d, h, n in righe])


def aggiorna_caparre(db: Session) -> int:
    """Rilegge l'arrivo del soggiorno di tutti i bonifici da clienti in entrata (non sistemati a mano): prima dalla
    causale, poi cercando l'ordinante tra gli ospiti delle prenotazioni Welcome (regola 'welcome:<codice>'); lo toglie
    ai movimenti che non sono più bonifici da clienti. Non fa commit. Restituisce quanti hanno un arrivo."""
    cat = db.query(TesoreriaCategoria.id).filter(TesoreriaCategoria.codice == CATEGORIA_CAPARRE).first()
    cat_id = cat[0] if cat else None
    da_leggere = and_(TesoreriaMovimento.categoria_id == cat_id, TesoreriaMovimento.importo > 0)
    movimenti = db.query(TesoreriaMovimento).filter(
        TesoreriaMovimento.arrivo_manuale.is_(False),
        or_(da_leggere, TesoreriaMovimento.arrivo.isnot(None), TesoreriaMovimento.arrivo_regola.isnot(None)),
    ).all()
    indice = None
    n = 0
    for m in movimenti:
        arrivo, regola, struttura = None, None, None
        if m.categoria_id == cat_id and m.importo > 0:
            arrivo, regola = leggi_arrivo(m.descrizione, m.data_contabile)
            struttura = leggi_struttura(m.descrizione) if arrivo else None
            if arrivo is None:
                indice = indice_welcome(db) if indice is None else indice
                trovata = abbina_prenotazione(f"{m.controparte or ''} {pulisci(m.descrizione)}", m.data_contabile, indice)
                if trovata:
                    arrivo, struttura, codice = trovata
                    regola = f"welcome:{codice}"[:20]
        m.arrivo, m.arrivo_regola, m.arrivo_struttura = arrivo, regola, struttura
        n += arrivo is not None
    return n


def movimento_json(m: TesoreriaMovimento, categorie: dict) -> dict:
    cat = categorie.get(m.categoria_id)
    return {
        "id": m.id,
        "conto_id": m.conto_id,
        "import_id": m.import_id,
        "data_contabile": m.data_contabile.isoformat(),
        "data_valuta": m.data_valuta.isoformat() if m.data_valuta else None,
        "importo": euro(m.importo),
        "descrizione": m.descrizione,
        "controparte": m.controparte,
        "causale": m.causale,
        "causale_abi": m.causale_abi,
        "categoria_id": m.categoria_id,
        "categoria_codice": cat.codice if cat else None,
        "categoria_nome": cat.nome if cat else None,
        "categoria_colore": cat.colore if cat else None,
        "categoria_manuale": m.categoria_manuale,
        "straordinario": m.straordinario,
        "note": m.note,
        "arrivo": m.arrivo.isoformat() if m.arrivo else None,
        "arrivo_struttura": m.arrivo_struttura,
        "arrivo_regola": m.arrivo_regola,
        "arrivo_manuale": m.arrivo_manuale,
    }


def mappa_categorie(db: Session) -> dict:
    return {c.id: c for c in db.query(TesoreriaCategoria).all()}


# ── Export (xlsx/csv/pdf con _risposta_tabella di Corrispettivi) ───────────────

def cella_importo(valore, formato: str):
    """Numero vero nell'xlsx; testo in formato italiano in csv ("1234,56", leggibile da Excel) e pdf
    ("1.234,56")."""
    if valore is None:
        return ""
    if formato == "xlsx":
        return round(float(valore), 2)
    testo = formatta_euro_it(valore).removesuffix(" €")
    return testo.replace(".", "") if formato == "csv" else testo


def cella_data(valore) -> str:
    return valore.strftime("%d/%m/%Y") if valore else ""
