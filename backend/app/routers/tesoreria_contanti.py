"""Tesoreria — pagamenti in contanti collegati alla Cassa di Corrispettivi (v4.43.0).

Il pagamento è **un'uscita della Cassa** (`cassa_movimenti`, tipo `rettifica`, importo negativo): unico dato, così chiude
la fattura e riduce il contante insieme. Qui c'è solo il collegamento a fornitore e scadenze (`tesoreria_contanti`):
- da Tesoreria, "Pagata in contanti" (`POST /contanti`) crea l'uscita in Cassa e il collegamento (serve anche il
  permesso di scrittura della Cassa, oggi admin);
- un'uscita già inserita in Cassa si collega con `PUT /contanti/{id}`; `GET /contanti` elenca le uscite con la
  proposta (fornitore dal nome scritto nella nota, fatture di pari importo).
Una scadenza pagata in contanti è "pagata a mano" nello Scadenzario (come modalità "In contanti (Cassa)"), esce
dagli abbinamenti con la banca e va nell'estratto conto del fornitore. Cancellata l'uscita in Cassa, cade tutto.
"""

from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import richiedi_admin
from app.database import get_db
from app.models.corrispettivi import CassaMovimento
from app.models.tesoreria import TesoreriaContanti, TesoreriaContantiScadenza, TesoreriaPagataManuale
from app.routers.tesoreria_shared import euro, puo_modificare, puo_vedere

router = APIRouter()

ZERO = Decimal("0.00")
TOLLERANZA = Decimal("0.01")
GIORNI_PRIMA, GIORNI_DOPO = 180, 30            # fatture proposte attorno alla data dell'uscita
MAX_FATTURE_PROPOSTA = 3
MAX_DOCUMENTI_COMBINAZIONI = 25
STATI_APERTI = ("aperta", "scaduta", "residuo", "da_confermare")
COME = "In contanti (Cassa)"


def _uscite(db: Session):
    """Uscite di contante vere: rettifiche negative, non di prova."""
    return db.query(CassaMovimento).filter(CassaMovimento.tipo == "rettifica", CassaMovimento.importo < 0,
                                           CassaMovimento.is_test.is_(False))


def pagate_contanti(db: Session) -> dict:
    """{chiave scadenza: {data, cassa_id, nota}} delle scadenze pagate con un'uscita di Cassa ancora valida."""
    out = {}
    for s, mov in db.query(TesoreriaContantiScadenza, CassaMovimento) \
            .join(TesoreriaContanti, TesoreriaContanti.id == TesoreriaContantiScadenza.contanti_id) \
            .join(CassaMovimento, CassaMovimento.id == TesoreriaContanti.cassa_movimento_id) \
            .filter(CassaMovimento.tipo == "rettifica", CassaMovimento.importo < 0, CassaMovimento.is_test.is_(False)):
        out[s.chiave] = {"data": mov.data, "cassa_id": mov.id, "nota": mov.note}
    return out


def contanti_per_fornitore(db: Session) -> dict:
    """{piva: [{cassa_id, data, importo (positivo), nota, scadenze: [TesoreriaContantiScadenza], scontrino}]}."""
    scad = {}
    for s in db.query(TesoreriaContantiScadenza):
        scad.setdefault(s.contanti_id, []).append(s)
    out = {}
    for c, mov in db.query(TesoreriaContanti, CassaMovimento) \
            .join(CassaMovimento, CassaMovimento.id == TesoreriaContanti.cassa_movimento_id) \
            .filter(CassaMovimento.tipo == "rettifica", CassaMovimento.importo < 0, CassaMovimento.is_test.is_(False)):
        out.setdefault(c.piva, []).append({"cassa_id": mov.id, "data": mov.data, "importo": -mov.importo,
                                           "nota": mov.note, "scadenze": scad.get(c.id, []),
                                           "scontrino": c.scontrino})
    return out


# ── Documenti di un fornitore e proposte ────────────────────────────────────────

def _contesto(db: Session) -> dict:
    """Fatture, scadenze e nomi dei fornitori, dagli stessi dati dell'estratto conto (`dati_fornitori`): anche i nomi
    con cui il fornitore compare in banca, per riconoscerlo nella nota ('marta gluten free' = MARTHA GLUTEN FREE DI
    BENELLI CINZIA, mentre le fatture dicono BENELLI CINZIA)."""
    from app.routers.tesoreria_fornitori import dati_fornitori
    dati = dati_fornitori(db)
    nomi, codici, fatture, banca = {}, {}, {}, {}
    for piva, righe in dati["fatture_di"].items():
        for r in righe:
            if r["fattura"].autofattura:
                continue
            nomi[piva] = r["fattura"].cedente_denominazione
            if r["codice_fornitore"]:
                codici.setdefault(piva, set()).add(r["codice_fornitore"])
            fatture.setdefault(piva, []).append(r)
    for mov_id, (piva, regola) in dati["assegnati"].items():
        controparte = dati["movimenti"][mov_id].controparte
        if regola != "nome_debole" and controparte and piva in nomi:
            banca.setdefault(piva, set()).add(controparte)
    return {"nomi": nomi, "codici": codici, "fatture": fatture, "scadenze": list(dati["scadenze"].values()),
            "banca": banca, "collegate": {s.chiave: s.contanti_id for s in db.query(TesoreriaContantiScadenza)}}


def documenti(ctx: dict, piva: str, intorno: date, gia_mie: set = frozenset()) -> list:
    """Scadenze Passcom aperte del fornitore + rate delle sue fatture elettroniche non in Passcom (ricevute tra 180
    giorni prima e 30 dopo la data), con l'importo da pagare."""
    out = []
    codici = ctx["codici"].get(piva, set())
    for s in ctx["scadenze"]:
        if s["codice_fornitore"] in codici and not s["pareggio"] and s["importo"] > 0 \
                and (s["stato"] in STATI_APERTI or s["chiave"] in gia_mie or s["chiave"] in ctx["collegate"]):
            out.append({"chiave": s["chiave"], "origine": "passcom", "numero": s["numero_documento"],
                        "data_documento": s["data_documento"], "data_scadenza": s["data_scadenza"],
                        "importo": s["aperto"] or s["importo"], "stato": s["stato"]})
    for r in ctx["fatture"].get(piva, []):
        f = r["fattura"]
        if r["passcom"] or f.nota_credito or not (intorno - timedelta(days=GIORNI_PRIMA) <= f.data_documento
                                                   <= intorno + timedelta(days=GIORNI_DOPO)):
            continue
        for rata in r["rate"]:
            out.append({"chiave": rata.chiave, "origine": "fattura", "numero": f.numero,
                        "data_documento": f.data_documento, "data_scadenza": rata.data_scadenza,
                        "importo": rata.importo, "stato": r["stato"]})
    for d in out:
        d["altro_contante"] = d["chiave"] in ctx["collegate"] and d["chiave"] not in gia_mie
    return sorted(out, key=lambda d: (d["data_documento"] or date.min, d["numero"] or ""))


def fornitore_dalla_nota(ctx: dict, nota: Optional[str]) -> Optional[str]:
    """Fornitore scritto nella nota dell'uscita ('vesti il lavoro', 'eurofrutta'): il più simile, se è uno solo."""
    from app.services.tesoreria_abbinamento import forza_nome, parole
    if not nota:
        return None
    pc = set(parole(nota))
    # per ogni fornitore il migliore tra il nome delle fatture e i nomi con cui compare in banca
    punti = {p: max((forza_nome(x, nota), len(pc & set(parole(x)))) for x in {n} | ctx.get("banca", {}).get(p, set()))
             for p, n in ctx["nomi"].items()}
    migliore = max(punti.values(), default=(0, 0))
    if migliore[0] == 0:
        return None
    vincitori = [p for p, v in punti.items() if v == migliore]
    return vincitori[0] if len(vincitori) == 1 else None


def proposta_documenti(docs: list, importo: Decimal) -> list:
    """Chiavi dei documenti che fanno esattamente l'importo: uno solo, o la sola combinazione di 2–3 documenti."""
    liberi = [d for d in docs if not d["altro_contante"]]
    for n in range(1, MAX_FATTURE_PROPOSTA + 1):
        if n > 1 and len(liberi) > MAX_DOCUMENTI_COMBINAZIONI:     # MARR: centinaia di scadenze aperte
            break
        trovate = [c for c in combinations(liberi, n) if abs(sum(d["importo"] for d in c) - importo) <= TOLLERANZA]
        if len(trovate) == 1:
            return [d["chiave"] for d in trovate[0]]
        if trovate:
            return []
    return []


# ── Scrittura ───────────────────────────────────────────────────────────────────

def _collega(db: Session, mov: CassaMovimento, piva: str, chiavi: list, ctx: dict, utente_id):
    if piva not in ctx["nomi"]:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    esistente = db.query(TesoreriaContanti).filter(TesoreriaContanti.cassa_movimento_id == mov.id).first()
    gia_mie = {s.chiave for s in db.query(TesoreriaContantiScadenza).filter(
        TesoreriaContantiScadenza.contanti_id == esistente.id)} if esistente else set()
    disponibili = {d["chiave"]: d for d in documenti(ctx, piva, mov.data, gia_mie)}
    chiavi = list(dict.fromkeys(chiavi or []))
    mancanti = [k for k in chiavi if k not in disponibili]
    if mancanti:
        raise HTTPException(400, f"Documenti non validi per questo fornitore: {len(mancanti)}")
    occupate = [k for k in chiavi if disponibili[k]["altro_contante"]]
    if occupate:
        raise HTTPException(409, "Una o più fatture sono già collegate a un'altra uscita di contante")
    # lo scontrino resta se si ricollega allo stesso fornitore senza fatture
    scontrino = bool(esistente and esistente.scontrino and esistente.piva == piva and not chiavi)
    if esistente:
        db.delete(esistente)
        db.flush()
    c = TesoreriaContanti(cassa_movimento_id=mov.id, piva=piva, fornitore=ctx["nomi"][piva], utente_id=utente_id,
                          scontrino=scontrino)
    db.add(c)
    db.flush()
    for k in chiavi:
        d = disponibili[k]
        db.add(TesoreriaContantiScadenza(contanti_id=c.id, chiave=k, numero_documento=d["numero"],
                                         codice_fornitore=next(iter(ctx["codici"].get(piva, [])), None),
                                         data_documento=d["data_documento"], data_scadenza=d["data_scadenza"],
                                         importo=d["importo"]))
    if chiavi:                          # niente doppioni con le pagate a mano e gli abbinamenti automatici
        from app.routers.tesoreria_abbinamenti import _togli_automatici
        db.query(TesoreriaPagataManuale).filter(TesoreriaPagataManuale.chiave.in_(chiavi)).delete(synchronize_session=False)
        _togli_automatici(db, chiavi)


def _uscita_o_404(db: Session, cassa_id: int) -> CassaMovimento:
    mov = _uscite(db).filter(CassaMovimento.id == cassa_id).first()
    if mov is None:
        raise HTTPException(404, "Uscita di contante non trovata in Cassa")
    return mov


def _doc_json(d: dict) -> dict:
    return {**d, "importo": euro(d["importo"])}


# ── Endpoint ────────────────────────────────────────────────────────────────────

@router.get("/contanti")
def elenco_contanti(anno: Optional[int] = None, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Uscite di contante della Cassa con il collegamento, o la proposta se non sono collegate."""
    ctx = _contesto(db)
    collegamenti = {c.cassa_movimento_id: c for c in db.query(TesoreriaContanti)}
    scad = {}
    for s in db.query(TesoreriaContantiScadenza):
        scad.setdefault(s.contanti_id, []).append(s)
    q = _uscite(db)
    if anno:
        q = q.filter(CassaMovimento.data >= date(anno, 1, 1), CassaMovimento.data <= date(anno, 12, 31))
    out = []
    for mov in q.order_by(CassaMovimento.data.desc(), CassaMovimento.id.desc()):
        importo = -mov.importo
        riga = {"cassa_id": mov.id, "data": mov.data, "importo": euro(importo), "nota": mov.note,
                "collegamento": None, "proposta": None}
        c = collegamenti.get(mov.id)
        if c:
            docs = scad.get(c.id, [])
            totale = sum((s.importo for s in docs), ZERO)
            riga["collegamento"] = {
                "piva": c.piva, "fornitore": c.fornitore, "totale_documenti": euro(totale),
                "differenza": euro(importo - totale) if docs else None,
                "documenti": [{"chiave": s.chiave, "numero": s.numero_documento, "data_documento": s.data_documento,
                               "importo": euro(s.importo)} for s in docs]}
        else:
            piva = fornitore_dalla_nota(ctx, mov.note)
            if piva:
                docs = documenti(ctx, piva, mov.data)
                scelte = proposta_documenti(docs, importo)
                riga["proposta"] = {"piva": piva, "fornitore": ctx["nomi"][piva], "chiavi": scelte,
                                    "documenti": [_doc_json(d) for d in docs if d["chiave"] in scelte]}
        out.append(riga)
    return out


@router.get("/contanti/documenti")
def documenti_fornitore(piva: str, data: date, cassa_id: Optional[int] = None, db: Session = Depends(get_db),
                        _=Depends(puo_vedere)):
    """Documenti che un pagamento in contanti del giorno `data` può chiudere (per la scelta a mano)."""
    ctx = _contesto(db)
    if piva not in ctx["nomi"]:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    gia_mie = set()
    if cassa_id:
        c = db.query(TesoreriaContanti).filter(TesoreriaContanti.cassa_movimento_id == cassa_id).first()
        if c:
            gia_mie = {s.chiave for s in db.query(TesoreriaContantiScadenza).filter(TesoreriaContantiScadenza.contanti_id == c.id)}
    return [{**_doc_json(d), "scelto": d["chiave"] in gia_mie} for d in documenti(ctx, piva, data, gia_mie)]


@router.post("/contanti")
def paga_in_contanti(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare),
                     _admin=Depends(richiedi_admin)):
    """Pagata in contanti: crea l'uscita in Cassa (rettifica negativa) e la collega a fornitore e documenti.
    `{data, importo (positivo), piva, chiavi: [...], nota?}`."""
    try:
        giorno = date.fromisoformat(str(body.get("data")))
        importo = Decimal(str(body.get("importo"))).quantize(Decimal("0.01"))
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Data o importo non validi")
    if importo <= 0:
        raise HTTPException(400, "L'importo pagato deve essere maggiore di zero")
    ctx = _contesto(db)
    piva = body.get("piva") or ""
    if piva not in ctx["nomi"]:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    chiavi = body.get("chiavi") or []
    numeri = ", ".join(d["numero"] or "" for d in documenti(ctx, piva, giorno) if d["chiave"] in chiavi)
    nota = (body.get("nota") or "").strip() or f"Contanti – {ctx['nomi'][piva]}{' ft ' + numeri if numeri else ''}"
    uid = getattr(utente, "id", None)
    mov = CassaMovimento(tipo="rettifica", data=giorno, importo=-importo, note=nota[:500], is_test=False,
                         created_by=uid, updated_by=uid)
    db.add(mov)
    db.flush()
    _collega(db, mov, piva, chiavi, ctx, uid)
    db.commit()
    return {"cassa_id": mov.id, "nota": mov.note}


@router.put("/contanti/{cassa_id}")
def collega_uscita(cassa_id: int, body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Collega un'uscita già inserita in Cassa a un fornitore e ai documenti che paga (`{piva, chiavi}`)."""
    mov = _uscita_o_404(db, cassa_id)
    _collega(db, mov, body.get("piva") or "", body.get("chiavi") or [], _contesto(db), getattr(utente, "id", None))
    db.commit()
    return {"cassa_id": cassa_id}


@router.put("/contanti/{cassa_id}/scontrino")
def scontrino_uscita(cassa_id: int, body: dict = Body(...), db: Session = Depends(get_db),
                     utente=Depends(puo_modificare)):
    """Uscita di contante al fornitore documentata da scontrino (`{scontrino: true|false}`), nessuna fattura: nell'estratto
    una riga in Avere la pareggia. Solo per uscite collegate a un fornitore e a nessuna fattura."""
    if body.get("scontrino") not in (True, False):
        raise HTTPException(400, "scontrino: true o false")
    c = db.query(TesoreriaContanti).filter(TesoreriaContanti.cassa_movimento_id == cassa_id).first()
    if c is None:
        raise HTTPException(404, "Uscita non collegata a un fornitore")
    if body["scontrino"] and db.query(TesoreriaContantiScadenza.id).filter(
            TesoreriaContantiScadenza.contanti_id == c.id).first() is not None:
        raise HTTPException(400, "L'uscita è collegata a fatture: scollegale prima")
    c.scontrino, c.utente_id = body["scontrino"], getattr(utente, "id", None)
    db.commit()
    return {"cassa_id": cassa_id, "scontrino": c.scontrino}


@router.delete("/contanti/{cassa_id}")
def scollega_uscita(cassa_id: int, db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """Toglie il collegamento (l'uscita resta in Cassa; le fatture tornano aperte)."""
    db.query(TesoreriaContanti).filter(TesoreriaContanti.cassa_movimento_id == cassa_id).delete()
    db.commit()
    return {"cassa_id": cassa_id}
