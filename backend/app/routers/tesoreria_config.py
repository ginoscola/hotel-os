"""Tesoreria — configurazione in sola lettura: conti (fido e scadenza), saldi, categorie, regole di classificazione.
Le scritture (e le soglie degli avvisi) si fanno in HotelOS v5: qui rispondono 410 con il rimando."""

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tesoreria import (
    TesoreriaCategoria,
    TesoreriaConto, TesoreriaMovimento, TesoreriaRegola, TesoreriaSaldo,
)
from app.routers.tesoreria_shared import (
    CATEGORIA_RIPIEGO, chiuso_in_v5, euro, mappa_categorie, puo_vedere,
)

router = APIRouter()


def _conto_json(c: TesoreriaConto, ultimo: Optional[TesoreriaSaldo] = None) -> dict:
    return {
        "id": c.id, "codice": c.codice, "nome": c.nome, "banca": c.banca, "tipo": c.tipo, "iban": c.iban,
        "fido": euro(c.fido), "fido_scadenza": c.fido_scadenza.isoformat() if c.fido_scadenza else None,
        "ha_import": c.ha_import, "testo_addebito": c.testo_addebito, "giorno_addebito": c.giorno_addebito, "colore": c.colore, "ordine": c.ordine, "attivo": c.attivo, "note": c.note,
        "ultimo_saldo": (
            {"data": ultimo.data.isoformat(), "saldo": euro(ultimo.saldo), "origine": ultimo.origine}
            if ultimo else None
        ),
    }


@router.get("/conti")
def lista_conti(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    ultime = db.query(TesoreriaSaldo.conto_id, func.max(TesoreriaSaldo.data).label("data")) \
        .group_by(TesoreriaSaldo.conto_id).subquery()
    saldi = {
        s.conto_id: s for s in db.query(TesoreriaSaldo).join(
            ultime, (ultime.c.conto_id == TesoreriaSaldo.conto_id) & (ultime.c.data == TesoreriaSaldo.data))
    }
    conti = db.query(TesoreriaConto).order_by(TesoreriaConto.ordine, TesoreriaConto.id).all()
    return [_conto_json(c, saldi.get(c.id)) for c in conti]


# ── Saldi ───────────────────────────────────────────────────────────────────────

def _saldo_json(s: TesoreriaSaldo) -> dict:
    return {"id": s.id, "conto_id": s.conto_id, "data": s.data.isoformat(), "saldo": euro(s.saldo),
            "origine": s.origine, "import_id": s.import_id, "carte_import_id": s.carte_import_id, "note": s.note}


@router.get("/saldi")
def lista_saldi(conto_id: Optional[int] = None, origine: Optional[str] = None, limite: int = 200,
                solo_carte: bool = False, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """`solo_carte`: saldi dei conti senza import della banca (carte e prepagate), a mano o dagli estratti PDF."""
    q = db.query(TesoreriaSaldo)
    if solo_carte:
        q = q.join(TesoreriaConto, TesoreriaConto.id == TesoreriaSaldo.conto_id).filter(TesoreriaConto.ha_import.is_(False))
    if conto_id:
        q = q.filter(TesoreriaSaldo.conto_id == conto_id)
    if origine:
        q = q.filter(TesoreriaSaldo.origine == origine)
    return [_saldo_json(s) for s in q.order_by(TesoreriaSaldo.data.desc(), TesoreriaSaldo.id.desc())
            .limit(max(1, min(limite, 2000)))]


# ── Categorie ───────────────────────────────────────────────────────────────────

def _categoria_json(c: TesoreriaCategoria, n_mov: int = 0, n_regole: int = 0) -> dict:
    return {"id": c.id, "codice": c.codice, "nome": c.nome, "tipo": c.tipo, "colore": c.colore,
            "ordine": c.ordine, "escludi_da_operativo": c.escludi_da_operativo, "attivo": c.attivo,
            "n_movimenti": n_mov, "n_regole": n_regole, "protetta": c.codice == CATEGORIA_RIPIEGO}


@router.get("/categorie")
def lista_categorie(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    n_mov = dict(db.query(TesoreriaMovimento.categoria_id, func.count()).group_by(TesoreriaMovimento.categoria_id))
    n_reg = dict(db.query(TesoreriaRegola.categoria_id, func.count()).group_by(TesoreriaRegola.categoria_id))
    return [_categoria_json(c, n_mov.get(c.id, 0), n_reg.get(c.id, 0))
            for c in db.query(TesoreriaCategoria).order_by(TesoreriaCategoria.ordine, TesoreriaCategoria.id)]


# ── Regole ──────────────────────────────────────────────────────────────────────

def _regola_json(r: TesoreriaRegola, categorie: dict) -> dict:
    cat = categorie.get(r.categoria_id)
    return {"id": r.id, "categoria_id": r.categoria_id, "categoria_nome": cat.nome if cat else None,
            "priorita": r.priorita, "campo": r.campo, "operatore": r.operatore, "valori": r.valori or [],
            "valori_anche": r.valori_anche or [], "segno": r.segno, "attiva": r.attiva, "note": r.note}


@router.get("/regole")
def lista_regole(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    categorie = mappa_categorie(db)
    return [_regola_json(r, categorie)
            for r in db.query(TesoreriaRegola).order_by(TesoreriaRegola.priorita, TesoreriaRegola.id)]


# ── Scritture passate a HotelOS v5 (410 con il rimando) ─────────────────────────

for _metodo, _percorso in (
    ("POST", "/conti"), ("PUT", "/conti/{conto_id}"),
    ("POST", "/saldi"), ("DELETE", "/saldi/{saldo_id}"),
    ("POST", "/categorie"), ("PUT", "/categorie/{categoria_id}"), ("DELETE", "/categorie/{categoria_id}"),
    ("POST", "/regole"), ("POST", "/regole/prova"), ("PUT", "/regole/{regola_id}"), ("DELETE", "/regole/{regola_id}"),
    ("POST", "/ricalcola"), ("PUT", "/soglie"),
):
    router.add_api_route(_percorso, chiuso_in_v5, methods=[_metodo], name=f"chiuso_{_metodo.lower()}_{_percorso}")
