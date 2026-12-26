"""Tesoreria — abbinamento delle scadenze Passcom con la banca (Fase 2).

La logica è in `services/tesoreria_abbinamento.abbina()` (pura). Qui: la fotografia corrente, le
esclusioni (confermati, scartati, pagate a mano), il salvataggio e gli endpoint di revisione.

- `ricalcola_abbinamenti(db)`: cancella gli abbinamenti `automatico`/`proposto` e li ricalcola sulla
  fotografia corrente. Chiamata dopo ogni import (scadenzario, fatture o estratto conto). Non fa commit.
- Conferma, scarto, abbinamento a mano, scadenze pagate a mano e fornitori pagati con carta si modificano in HotelOS v5
  (stesse tabelle, v4.70.0): qui rispondono 410; il ricalcolo rispetta le scelte fatte là.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.revenue import AppConfig
from app.models.tesoreria import (
    TesoreriaAbbinamento, TesoreriaAbbinamentoMovimento, TesoreriaAbbinamentoScadenza, TesoreriaConto,
    TesoreriaFornitoreBanca, TesoreriaMovimento, TesoreriaPagataManuale, TesoreriaScadenza, TesoreriaScadImport,
)
from app.routers.tesoreria_shared import URL_CASH_FLOW_V5, chiudi_rotte, euro, puo_vedere
from app.services.tesoreria_abbinamento import (
    ABI_PAGAMENTI, MovimentoUscita, ScadenzaDaAbbinare, abbina, forza_nome,
)
from app.services.tesoreria_fatture import PREFISSO_CHIAVE
from app.services.tesoreria_scadenzario import e_residuo, per_fornitore, unisci_fotografia

router = APIRouter()

STATI_ATTIVI = ("automatico", "proposto", "confermato")
FINESTRA_CANDIDATI = 90            # giorni attorno alla scadenza per l'abbinamento manuale
CHIAVE_FORNITORI_CARTA = "tesoreria_fornitori_carta"


def fornitori_carta(db: Session) -> dict:
    """{codice fornitore Passcom: ragione sociale} dei fornitori pagati sempre con carta."""
    riga = db.query(AppConfig).filter(AppConfig.key == CHIAVE_FORNITORI_CARTA).first()
    try:
        return {f["codice_fornitore"]: f["fornitore"] for f in json.loads(riga.value)} if riga else {}
    except (ValueError, KeyError, TypeError):
        return {}


# ── Fotografia corrente ─────────────────────────────────────────────────────────

def fotografia_corrente(db: Session) -> tuple:
    """(data della fotografia più recente, scadenze): per ogni anno contabile l'import con la data più
    recente, uniti senza doppioni di chiave. (None, []) se non c'è nessuno scadenzario."""
    ultimi = {}
    for imp in db.query(TesoreriaScadImport).order_by(TesoreriaScadImport.data_fotografia, TesoreriaScadImport.id):
        ultimi[imp.anno_contabile] = imp
    if not ultimi:
        return None, []
    gruppi = [
        db.query(TesoreriaScadenza).filter(TesoreriaScadenza.import_id == imp.id).order_by(TesoreriaScadenza.id).all()
        for imp in ultimi.values()
    ]
    return max(i.data_fotografia for i in ultimi.values()), unisci_fotografia(gruppi)


def _alias(db: Session) -> dict:
    out = {}
    for codice, nome in db.query(TesoreriaFornitoreBanca.codice_fornitore, TesoreriaFornitoreBanca.nome_banca):
        out.setdefault(codice, set()).add(nome)
    return out


def _chiavi_in(db: Session, stati) -> set:
    return {k for (k,) in db.query(TesoreriaAbbinamentoScadenza.chiave)
            .join(TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoScadenza.abbinamento_id)
            .filter(TesoreriaAbbinamento.stato.in_(stati))}


def _movimenti_in(db: Session, stati) -> set:
    return {m for (m,) in db.query(TesoreriaAbbinamentoMovimento.movimento_id)
            .join(TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoMovimento.abbinamento_id)
            .filter(TesoreriaAbbinamento.stato.in_(stati))}


def _coppie_scartate(db: Session) -> set:
    scad = {}
    for abb_id, chiave in db.query(TesoreriaAbbinamentoScadenza.abbinamento_id, TesoreriaAbbinamentoScadenza.chiave) \
            .join(TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoScadenza.abbinamento_id) \
            .filter(TesoreriaAbbinamento.stato == "scartato"):
        scad.setdefault(abb_id, []).append(chiave)
    coppie = set()
    for abb_id, mov_id in db.query(TesoreriaAbbinamentoMovimento.abbinamento_id, TesoreriaAbbinamentoMovimento.movimento_id) \
            .filter(TesoreriaAbbinamentoMovimento.abbinamento_id.in_(list(scad) or [0])):
        coppie.update((k, mov_id) for k in scad[abb_id])
    return coppie


def _uscite_pagamento(db: Session, esclusi: set, da: Optional[date] = None, a: Optional[date] = None) -> list:
    q = db.query(TesoreriaMovimento).join(TesoreriaConto, TesoreriaConto.id == TesoreriaMovimento.conto_id) \
        .filter(TesoreriaConto.tipo == "conto", TesoreriaMovimento.importo < 0,
                TesoreriaMovimento.causale_abi.in_(ABI_PAGAMENTI))
    if da:
        q = q.filter(TesoreriaMovimento.data_contabile >= da)
    if a:
        q = q.filter(TesoreriaMovimento.data_contabile <= a)
    return [MovimentoUscita(id=m.id, data=m.data_contabile, importo=m.importo, causale_abi=m.causale_abi,
                            controparte=m.controparte, testo=f"{m.causale or ''} {m.descrizione}")
            for m in q if m.id not in esclusi]


def _da_abbinare(scadenze: list, data_foto: date, escluse: set) -> list:
    """Scadenze aperte da abbinare: senza pareggi, fornitori saldati, residui, confermate e pagate a mano.
    Le note di credito restano: entrano nelle somme delle Ri.Ba. (MARR)."""
    saldati = {f["codice_fornitore"] for f in per_fornitore(scadenze, data_foto) if f["netto"] <= 0}
    return [
        ScadenzaDaAbbinare(chiave=s.chiave, data_scadenza=s.data_scadenza, tipo_pagamento=s.tipo_pagamento,
                           codice_fornitore=s.codice_fornitore, fornitore=s.fornitore, importo=s.importo,
                           numero_documento=s.numero_documento, data_documento=s.data_documento)
        for s in scadenze
        if not s.pareggio and s.codice_fornitore not in saldati
        and not e_residuo(s, data_foto) and s.chiave not in escluse
    ]


def _crea(db: Session, stato: str, regola: str, nota: Optional[str], scadenze: list, movimenti_id: list,
          utente_id=None) -> TesoreriaAbbinamento:
    abb = TesoreriaAbbinamento(stato=stato, regola=regola, nota=nota or None,
                               codice_fornitore=scadenze[0].codice_fornitore, fornitore=scadenze[0].fornitore,
                               utente_id=utente_id,
                               confermato_at=datetime.now(timezone.utc) if stato == "confermato" else None)
    db.add(abb)
    db.flush()
    db.bulk_insert_mappings(TesoreriaAbbinamentoScadenza, [
        {"abbinamento_id": abb.id, "chiave": s.chiave, "data_scadenza": s.data_scadenza,
         "data_documento": s.data_documento, "numero_documento": s.numero_documento,
         "tipo_pagamento": s.tipo_pagamento, "importo": s.importo} for s in scadenze
    ])
    db.bulk_insert_mappings(TesoreriaAbbinamentoMovimento,
                            [{"abbinamento_id": abb.id, "movimento_id": m} for m in movimenti_id])
    return abb


def ricalcola_abbinamenti(db: Session) -> dict:
    """Ricalcola gli abbinamenti automatici e proposti sulla fotografia corrente. Non fa commit."""
    db.query(TesoreriaAbbinamento).filter(TesoreriaAbbinamento.stato.in_(("automatico", "proposto"))) \
        .delete(synchronize_session=False)
    # abbinamenti rimasti senza movimenti (import della banca eliminato)
    senza = db.query(TesoreriaAbbinamento.id).outerjoin(
        TesoreriaAbbinamentoMovimento, TesoreriaAbbinamentoMovimento.abbinamento_id == TesoreriaAbbinamento.id,
    ).filter(TesoreriaAbbinamentoMovimento.id.is_(None))
    db.query(TesoreriaAbbinamento).filter(TesoreriaAbbinamento.id.in_(senza.scalar_subquery())) \
        .delete(synchronize_session=False)
    db.flush()

    from app.routers.tesoreria_fatture_stato import _contesto, aggiorna_fornitori_piva, rate_xml_da_abbinare
    data_foto, scadenze = fotografia_corrente(db)
    from app.routers.tesoreria_contanti import pagate_contanti
    escluse = _chiavi_in(db, ("confermato",)) | {k for (k,) in db.query(TesoreriaPagataManuale.chiave)} \
        | set(pagate_contanti(db))
    carta = fornitori_carta(db)
    da = _da_abbinare([s for s in scadenze if s.codice_fornitore not in carta], data_foto, escluse) if scadenze else []
    # Fase 5: rate delle fatture ricevute non presenti in Passcom, cercate in banca con lo stesso motore
    ctx = _contesto(db)
    aggiorna_fornitori_piva(db, ctx)
    da += [r for r in rate_xml_da_abbinare(db, ctx=ctx) if r.chiave not in escluse]
    if not da:
        return {"n_automatici": 0, "n_proposti": 0, "n_scadenze_automatiche": 0, "n_scadenze_proposte": 0}
    movimenti = _uscite_pagamento(db, _movimenti_in(db, ("confermato",)))
    per_chiave = {s.chiave: s for s in da}
    proposte = abbina(da, movimenti, _alias(db), _coppie_scartate(db))
    for p in proposte:
        _crea(db, p.stato, p.regola, p.nota, [per_chiave[k] for k in p.chiavi], p.movimenti)
    db.flush()
    conta = lambda stato, campo: sum(len(getattr(p, campo)) if campo else 1 for p in proposte if p.stato == stato)
    return {"n_automatici": conta("automatico", None), "n_proposti": conta("proposto", None),
            "n_scadenze_automatiche": conta("automatico", "chiavi"), "n_scadenze_proposte": conta("proposto", "chiavi")}


def _abbinamenti_json(db: Session, abbinamenti: list) -> list:
    ids = [a.id for a in abbinamenti] or [0]
    scad, mov = {}, {}
    for s in db.query(TesoreriaAbbinamentoScadenza).filter(TesoreriaAbbinamentoScadenza.abbinamento_id.in_(ids)) \
            .order_by(TesoreriaAbbinamentoScadenza.data_scadenza, TesoreriaAbbinamentoScadenza.id):
        scad.setdefault(s.abbinamento_id, []).append(s)
    for abb_id, m in db.query(TesoreriaAbbinamentoMovimento.abbinamento_id, TesoreriaMovimento) \
            .join(TesoreriaMovimento, TesoreriaMovimento.id == TesoreriaAbbinamentoMovimento.movimento_id) \
            .filter(TesoreriaAbbinamentoMovimento.abbinamento_id.in_(ids)).order_by(TesoreriaMovimento.data_contabile):
        mov.setdefault(abb_id, []).append(m)
    out = []
    for a in abbinamenti:
        ss, mm = scad.get(a.id, []), mov.get(a.id, [])
        tot_s = sum((s.importo for s in ss), Decimal("0"))
        tot_m = -sum((m.importo for m in mm), Decimal("0"))
        out.append({
            "id": a.id, "stato": a.stato, "regola": a.regola, "nota": a.nota,
            "codice_fornitore": a.codice_fornitore, "fornitore": a.fornitore,
            "totale_scadenze": euro(tot_s), "totale_movimenti": euro(tot_m), "differenza": euro(tot_m - tot_s),
            "n_scadenze": len(ss),
            "scadenze": [{"chiave": s.chiave, "data_scadenza": s.data_scadenza.isoformat(),
                          "data_documento": s.data_documento.isoformat() if s.data_documento else None,
                          "numero_documento": s.numero_documento, "tipo_pagamento": s.tipo_pagamento,
                          "importo": euro(s.importo)} for s in ss],
            "movimenti": [{"id": m.id, "conto_id": m.conto_id, "data_contabile": m.data_contabile.isoformat(),
                           "importo": euro(m.importo), "controparte": m.controparte, "causale": m.causale,
                           "causale_abi": m.causale_abi} for m in mm],
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "confermato_at": a.confermato_at.isoformat() if a.confermato_at else None,
        })
    return out


def _scadenze_correnti(db: Session, chiavi: list) -> list:
    if not chiavi:
        raise HTTPException(400, "Nessuna scadenza indicata")
    _, scadenze = fotografia_corrente(db)
    per_chiave = {s.chiave: s for s in scadenze}
    if any(k.startswith(PREFISSO_CHIAVE) for k in chiavi):         # rate di fatture ricevute non in Passcom (Fase 5)
        from app.routers.tesoreria_fatture_stato import rate_xml_da_abbinare
        per_chiave.update({r.chiave: r for r in rate_xml_da_abbinare(db)})
    mancanti = [k for k in chiavi if k not in per_chiave]
    if mancanti:
        raise HTTPException(400, f"Scadenze non presenti nell'ultimo scadenzario: {len(mancanti)}")
    return [per_chiave[k] for k in dict.fromkeys(chiavi)]


def _togli_automatici(db: Session, chiavi: list):
    """Elimina gli abbinamenti automatici/proposti che coinvolgono queste scadenze."""
    ids = db.query(TesoreriaAbbinamentoScadenza.abbinamento_id).join(
        TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoScadenza.abbinamento_id,
    ).filter(TesoreriaAbbinamentoScadenza.chiave.in_(chiavi),
             TesoreriaAbbinamento.stato.in_(("automatico", "proposto")))
    db.query(TesoreriaAbbinamento).filter(TesoreriaAbbinamento.id.in_(ids.scalar_subquery())) \
        .delete(synchronize_session=False)


# ── Endpoint ────────────────────────────────────────────────────────────────────

@router.get("/scadenzario/abbinamenti")
def elenco_abbinamenti(
    stato: Optional[str] = Query(None, pattern="^(automatico|proposto|confermato|scartato)$"),
    codice_fornitore: Optional[str] = None,
    db: Session = Depends(get_db),
    _=Depends(puo_vedere),
):
    q = db.query(TesoreriaAbbinamento)
    if stato:
        q = q.filter(TesoreriaAbbinamento.stato == stato)
    if codice_fornitore:
        q = q.filter(TesoreriaAbbinamento.codice_fornitore == codice_fornitore)
    conteggi = dict(db.query(TesoreriaAbbinamento.stato, func.count(TesoreriaAbbinamento.id))
                    .group_by(TesoreriaAbbinamento.stato).all())
    return {"conteggi": {s: conteggi.get(s, 0) for s in ("automatico", "proposto", "confermato", "scartato")},
            "abbinamenti": _abbinamenti_json(db, q.order_by(TesoreriaAbbinamento.fornitore, TesoreriaAbbinamento.id).all())}


@router.get("/scadenzario/movimenti-candidati")
def movimenti_candidati(chiave: str, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Uscite bancarie per l'abbinamento manuale di una scadenza: ±90 giorni, non già confermate,
    ordinate per somiglianza del nome, vicinanza dell'importo e della data."""
    s = _scadenze_correnti(db, [chiave])[0]
    alias = _alias(db).get(s.codice_fornitore, set())
    usati = _movimenti_in(db, ("confermato",))
    mov = _uscite_pagamento(db, usati, s.data_scadenza - timedelta(days=FINESTRA_CANDIDATI),
                            s.data_scadenza + timedelta(days=FINESTRA_CANDIDATI))
    righe = sorted(mov, key=lambda m: (-forza_nome(s.fornitore, m.controparte, alias),
                                       abs(-m.importo - s.importo), abs((m.data - s.data_scadenza).days)))[:30]
    return [{"id": m.id, "data_contabile": m.data.isoformat(), "importo": euro(m.importo),
             "controparte": m.controparte, "causale_abi": m.causale_abi, "testo": m.testo.strip()[:200],
             "forza_nome": forza_nome(s.fornitore, m.controparte, alias)} for m in righe]


@router.get("/scadenzario/pagate-manuali")
def elenco_pagate(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    return [
        {"chiave": p.chiave, "data_pagamento": p.data_pagamento.isoformat() if p.data_pagamento else None,
         "nota": p.nota, "codice_fornitore": p.codice_fornitore, "fornitore": p.fornitore,
         "data_scadenza": p.data_scadenza.isoformat(), "numero_documento": p.numero_documento,
         "importo": euro(p.importo), "created_at": p.created_at.isoformat() if p.created_at else None}
        for p in db.query(TesoreriaPagataManuale).order_by(TesoreriaPagataManuale.data_scadenza)
    ]


# ── Fornitori pagati con carta ──────────────────────────────────────────────────

@router.get("/scadenzario/fornitori-carta")
def elenco_fornitori_carta(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    return [{"codice_fornitore": c, "fornitore": n} for c, n in sorted(fornitori_carta(db).items(), key=lambda x: x[1])]


# ── Scritture passate a HotelOS v5 (410 con il rimando) ─────────────────────────

chiudi_rotte(router, "Abbinamenti, scadenze pagate a mano e fornitori pagati con carta si modificano in HotelOS v5: "
             f"{URL_CASH_FLOW_V5}/scadenzario", (
                 ("POST", "/scadenzario/abbinamenti/ricalcola"), ("POST", "/scadenzario/abbinamenti/conferma"),
                 ("POST", "/scadenzario/abbinamenti/scarta"), ("DELETE", "/scadenzario/abbinamenti/{abbinamento_id}"),
                 ("POST", "/scadenzario/abbinamenti/manuale"), ("POST", "/scadenzario/pagate-manuali"),
                 ("POST", "/scadenzario/pagate-manuali/rimuovi"), ("PUT", "/scadenzario/fornitori-carta"),
             ))
