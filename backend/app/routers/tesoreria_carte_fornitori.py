"""Tesoreria — spese con carta e fornitori (v4.47.0, passo 2 degli estratti delle carte).

`carte_attribuite(db, fatture)` è l'unico punto che decide a chi va ogni spesa con carta e quale fattura paga (regole
in `services/tesoreria_carte_attribuzione.py`). La usano:
- lo stato delle fatture XML e delle scadenze Passcom (`pagata_carta`: non sono più debiti nella previsione);
- gli estratti conto dei fornitori (righe `carta` con la spesa vera al posto della "carta presunta").
Endpoint per la lista "Spese con carta da assegnare" e per le scelte (per spesa o per nome in carta).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tesoreria import (
    TesoreriaCartaImport, TesoreriaCartaNome, TesoreriaCartaSpesa, TesoreriaCartaSpesaFornitore, TesoreriaConto,
    TesoreriaFattura,
)
from app.routers.tesoreria_shared import euro, puo_modificare, puo_vedere
from app.services.tesoreria_abbinamento import forza_nome
from app.services.tesoreria_carte_attribuzione import (
    DA_ASSEGNARE, REGOLE_CARTA, FatturaCandidata, attribuisci, nome_carta,
)
from app.services.tesoreria_fatture import TIPI_ESTERI_ASSEGNABILI, rata_estera

router = APIRouter()

ZERO = Decimal("0.00")


def _piva(f) -> str:
    return f.cedente_piva or f.cedente_cf or f"ID{f.id}"


def data_spesa(f) -> date:
    """Giorno a cui si riferisce il pagamento di una fattura: per le integrazioni estere (TD16–19) quello della fattura
    originale (l'integrazione si registra settimane dopo), altrimenti la data del documento."""
    if f.autofattura and f.tipo_documento in TIPI_ESTERI_ASSEGNABILI:
        return rata_estera(f).data_scadenza
    return f.data_documento


def fatture_candidate(fatture: list) -> list:
    """Fatture che una spesa con carta può pagare, con gli importi possibili: il totale, il netto della ritenuta;
    per le integrazioni estere (TD16–19: Google, Meta…) l'imponibile. Escluse note di credito e altre autofatture."""
    out = []
    for f in fatture:
        if f.nota_credito:
            continue
        if f.autofattura:
            if f.tipo_documento not in TIPI_ESTERI_ASSEGNABILI or f.imponibile is None:
                continue
            importi = {f.imponibile}
        else:
            importi = {f.totale} | ({f.totale - f.ritenuta} if f.ritenuta else set())
        out.append(FatturaCandidata(f.impronta, _piva(f), f.cedente_denominazione, data_spesa(f),
                                    frozenset(i for i in importi if i and i > 0), f.numero))
    return out


def carte_attribuite(db: Session, fatture: list) -> dict:
    """{spese: [(spesa, Attribuzione, codice conto, nome conto)], per_piva: {piva: [...]}, fatture: {impronta:
    spesa}, copertura: (primo giorno, ultimo giorno) coperti dagli estratti delle carte di credito}.
    `fatture`: TesoreriaFattura (anche caricate con load_only: servono intestazione e importi)."""
    spese = db.query(TesoreriaCartaSpesa).all()
    if not spese:
        return {"spese": [], "per_piva": {}, "fatture": {}, "copertura": None}
    conti = {c.id: c for c in db.query(TesoreriaConto)}
    nomi_fornitori = {}
    for f in sorted(fatture, key=lambda f: f.data_documento):
        nomi_fornitori[_piva(f)] = f.cedente_denominazione
    righe_manuali = db.query(TesoreriaCartaSpesaFornitore).all()
    manuali = {m.spesa_id: m.piva for m in righe_manuali}
    scontrini = {m.spesa_id: m.scontrino for m in righe_manuali if m.scontrino is not None}
    nomi = db.query(TesoreriaCartaNome).all()
    imparati = {n.nome: n.piva for n in nomi}
    attr = attribuisci(spese, fatture_candidate(fatture), nomi_fornitori, manuali, imparati, scontrini,
                       frozenset(n.nome for n in nomi if n.scontrino and n.piva))
    righe, per_piva, pagate = [], defaultdict(list), {}
    for s in sorted(spese, key=lambda s: (s.data_operazione, s.id)):
        a = attr.get(s.id)
        if a is None:               # costi della carta, ricariche
            continue
        conto = conti.get(s.conto_id)
        r = (s, a, conto.codice if conto else "", conto.nome if conto else "")
        righe.append(r)
        if a.piva:
            per_piva[a.piva].append(r)
        if a.fattura:
            pagate[a.fattura] = s
    # giorni coperti dagli estratti di **tutte** le carte di credito (non si sa con quale carta paga un fornitore):
    # dal più tardo dei primi giorni al più presto degli ultimi (Amex dal 07/01/2026: manca l'estratto del 06/01)
    periodi = defaultdict(list)
    for conto_id, da, a in db.query(TesoreriaCartaImport.conto_id, TesoreriaCartaImport.periodo_da,
                                    TesoreriaCartaImport.periodo_a):
        if conti.get(conto_id) is not None and conti[conto_id].tipo == "carta_credito" and da and a:
            periodi[conto_id].append((da, a))
    copertura = None
    if periodi:
        da = max(min(p[0] for p in v) for v in periodi.values())
        a = min(max(p[1] for p in v) for v in periodi.values())
        copertura = (da, a) if da <= a else None
    return {"spese": righe, "per_piva": dict(per_piva), "fatture": pagate, "copertura": copertura}


def coperta(copertura: Optional[tuple], giorno: date) -> bool:
    """Giorno coperto dagli estratti delle carte importati: lì le spese vere sostituiscono la "carta presunta"."""
    return bool(copertura) and copertura[0] <= giorno <= copertura[1]


def descrizione_spesa(s, nome_conto: str) -> str:
    valuta = f" ({euro(s.importo_valuta)} {s.valuta})" if s.valuta and s.importo_valuta else ""
    return f"{'Storno' if s.importo < 0 else 'Pagata'} con {nome_conto} – {s.descrizione}{valuta}"


# ── Endpoint ────────────────────────────────────────────────────────────────────

def _fatture(db: Session) -> list:
    from app.routers.tesoreria_fatture_stato import carica_fatture
    return carica_fatture(db)


def _spesa_json(s, a, codice: str, nomi: dict, numeri: dict) -> dict:
    return {"id": s.id, "conto_codice": codice, "data_operazione": s.data_operazione.isoformat(),
            "descrizione": s.descrizione, "nome_carta": nome_carta(s.descrizione), "importo": euro(s.importo),
            "importo_valuta": euro(s.importo_valuta), "valuta": s.valuta, "carta": s.carta,
            "piva": a.piva, "fornitore": nomi.get(a.piva) if a.piva else None,
            "regola": a.regola, "come": REGOLE_CARTA.get(a.regola) if a.regola else None,
            "scontrino": a.regola in ("manuale", "nome") and a.piva is None,
            "scontrino_fornitore": a.scontrino,
            "fattura": numeri.get(a.fattura) if a.fattura else None}


def _nomi_numeri(fatture: list) -> tuple:
    nomi, numeri = {}, {}
    for f in sorted(fatture, key=lambda f: f.data_documento):
        nomi[_piva(f)] = f.cedente_denominazione
        numeri[f.impronta] = f"{f.numero} del {f.data_documento.strftime('%d/%m/%Y')}"
    return nomi, numeri


@router.get("/carte/spese-fornitori")
def spese_con_fornitore(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Tutte le spese con carta (esclusi costi e ricariche) con il fornitore e la regola che l'ha scelto."""
    fatture = _fatture(db)
    nomi, numeri = _nomi_numeri(fatture)
    dati = carte_attribuite(db, fatture)
    return [_spesa_json(s, a, codice, nomi, numeri) for s, a, codice, _ in dati["spese"]]


@router.get("/carte/da-assegnare")
def da_assegnare(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Lista da smaltire: spese con carta senza fornitore, raggruppate per nome in carta (dal gruppo più pesante), con
    i fornitori dal nome simile come proposta. Più il riepilogo di tutte le spese per regola."""
    fatture = _fatture(db)
    nomi, numeri = _nomi_numeri(fatture)
    dati = carte_attribuite(db, fatture)
    gruppi, riepilogo = {}, defaultdict(lambda: {"n": 0, "importo": ZERO})
    for s, a, codice, _ in dati["spese"]:
        chiave = "scontrino" if a.regola and a.piva is None else (a.regola or "da_assegnare")
        riepilogo[chiave]["n"] += 1
        riepilogo[chiave]["importo"] += s.importo
        if a.regola is not None:
            continue
        nome = nome_carta(s.descrizione)
        g = gruppi.setdefault(nome, {"nome_carta": nome, "esempio": s.descrizione, "conti": set(), "n": 0,
                                     "totale": ZERO, "spese": []})
        g["conti"].add(codice)
        g["n"] += 1
        g["totale"] += s.importo
        g["spese"].append(_spesa_json(s, a, codice, nomi, numeri))
    out = []
    for g in sorted(gruppi.values(), key=lambda g: (-g["totale"], g["nome_carta"])):
        proposte = sorted(((p, n) for p, n in nomi.items() if forza_nome(n, g["nome_carta"]) >= 1
                           or forza_nome(n, g["esempio"]) >= 1), key=lambda x: x[1])[:5]
        out.append(dict(g, conti=sorted(g["conti"]), totale=euro(g["totale"]),
                        proposte=[{"piva": p, "nome": n} for p, n in proposte]))
    return {"gruppi": out, "fornitori": _elenco_fornitori(nomi),
            "riepilogo": {k: {"n": v["n"], "importo": euro(v["importo"])} for k, v in riepilogo.items()}}


def _elenco_fornitori(nomi: dict) -> list:
    """Fornitori (partita IVA, ultima ragione sociale) per le tendine, in ordine di nome."""
    return [{"piva": p, "nome": n} for p, n in sorted(nomi.items(), key=lambda x: x[1].lower())]


def _controlla_piva(db: Session, piva: Optional[str]) -> Optional[str]:
    piva = (piva or "").strip() or None
    if piva and db.query(TesoreriaFattura.id).filter(
            (TesoreriaFattura.cedente_piva == piva) | (TesoreriaFattura.cedente_cf == piva)).first() is None:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    return piva


def _scegli(db: Session, ids: list, body: dict, utente) -> Optional[str]:
    """Scelta a mano per le spese `ids`: `{piva}`, `{piva: null}` = scontrino, `{da_assegnare: true}` = "Non è suo"."""
    piva = DA_ASSEGNARE if body.get("da_assegnare") else _controlla_piva(db, body.get("piva"))
    spese = {s.id: s for s in db.query(TesoreriaCartaSpesa).filter(TesoreriaCartaSpesa.id.in_(ids))}
    if not ids or len(spese) != len(set(ids)):
        raise HTTPException(404, "Spesa non trovata")
    if any(s.tipo != "spesa" for s in spese.values()):
        raise HTTPException(400, "Costi della carta e ricariche non vanno ai fornitori")
    righe = {r.spesa_id: r for r in db.query(TesoreriaCartaSpesaFornitore)
             .filter(TesoreriaCartaSpesaFornitore.spesa_id.in_(ids))}
    for i in set(ids):
        riga = righe.get(i)
        if riga is None:
            riga = TesoreriaCartaSpesaFornitore(spesa_id=i)
            db.add(riga)
        riga.piva, riga.utente_id = piva, getattr(utente, "id", None)
    db.commit()
    return piva


@router.put("/carte/spese/fornitore")
def assegna_spese(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Stessa scelta per più spese (`{ids, piva}`): "Solo queste spese", senza imparare il nome in carta."""
    ids = [int(i) for i in body.get("ids") or []]
    return {"n": len(set(ids)), "piva": _scegli(db, ids, body, utente)}


@router.put("/carte/spese/{spesa_id}/fornitore")
def assegna_spesa(spesa_id: int, body: dict = Body(...), db: Session = Depends(get_db),
                  utente=Depends(puo_modificare)):
    """Fornitore di una spesa scelto a mano: `{piva}`; `{piva: null}` = "Nessun fornitore (scontrino)";
    `{da_assegnare: true}` = "Non è suo" (torna nella lista da assegnare)."""
    return {"spesa_id": spesa_id, "piva": _scegli(db, [spesa_id], body, utente)}


@router.put("/carte/spese/{spesa_id}/scontrino")
def scontrino_spesa(spesa_id: int, body: dict = Body(...), db: Session = Depends(get_db),
                    utente=Depends(puo_modificare)):
    """Spesa del fornitore documentata da scontrino (`{scontrino: true}`), nessuna fattura elettronica: nell'estratto
    una riga in Avere la pareggia. `{scontrino: false}` = ha la fattura (anche con il nome «di solito scontrino");
    `{scontrino: null}` = come il nome in carta. Il fornitore resta quello attuale (fissato sulla spesa)."""
    valore = body.get("scontrino")
    if valore not in (True, False, None):
        raise HTTPException(400, "scontrino: true, false o null")
    spesa = db.get(TesoreriaCartaSpesa, spesa_id)
    if spesa is None:
        raise HTTPException(404, "Spesa non trovata")
    riga = db.query(TesoreriaCartaSpesaFornitore).filter_by(spesa_id=spesa_id).first()
    if riga is None:
        if valore is None:
            return {"spesa_id": spesa_id, "scontrino": None}
        fatture = _fatture(db)
        attuale = next((a for s, a, _c, _n in carte_attribuite(db, fatture)["spese"] if s.id == spesa_id), None)
        if attuale is None or not attuale.piva:
            raise HTTPException(400, "La spesa non è attribuita a un fornitore")
        riga = TesoreriaCartaSpesaFornitore(spesa_id=spesa_id, piva=attuale.piva)
        db.add(riga)
    elif not riga.piva and valore is not None:
        raise HTTPException(400, "La spesa non è attribuita a un fornitore")
    riga.scontrino, riga.utente_id = valore, getattr(utente, "id", None)
    db.commit()
    return {"spesa_id": spesa_id, "scontrino": valore}


@router.delete("/carte/spese/{spesa_id}/fornitore")
def togli_spesa(spesa_id: int, db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """Torna all'attribuzione automatica."""
    db.query(TesoreriaCartaSpesaFornitore).filter_by(spesa_id=spesa_id).delete()
    db.commit()
    return {"spesa_id": spesa_id}


@router.get("/carte/nomi")
def nomi_imparati(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Nomi in carta imparati con il loro fornitore (null = scontrini), il numero di spese con quel nome, e l'elenco
    dei fornitori per cambiarlo."""
    nomi, _n = _nomi_numeri(_fatture(db))
    quante = defaultdict(int)
    for (descrizione,) in db.query(TesoreriaCartaSpesa.descrizione).filter(TesoreriaCartaSpesa.tipo == "spesa"):
        quante[nome_carta(descrizione)] += 1
    return {"nomi": [{"nome_carta": n.nome, "piva": n.piva, "fornitore": nomi.get(n.piva) if n.piva else None,
                      "scontrino": n.scontrino,
                      "esempio": n.esempio, "n_spese": quante.get(n.nome, 0)}
                     for n in db.query(TesoreriaCartaNome).order_by(TesoreriaCartaNome.nome)],
            "fornitori": _elenco_fornitori(nomi)}


@router.put("/carte/nomi")
def impara_nome(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Tutte le spese con questo nome in carta (`{nome_carta, piva}`, piva null = scontrini) vanno a quel fornitore.
    Si può passare `descrizione` (riga originale) invece di `nome_carta`. `scontrino: true` = «di solito scontrino»
    (solo con un fornitore; omesso = resta com'era)."""
    nome = (body.get("nome_carta") or "").strip() or nome_carta(body.get("descrizione"))
    if not nome:
        raise HTTPException(400, "Nome in carta mancante")
    piva = _controlla_piva(db, body.get("piva"))
    riga = db.query(TesoreriaCartaNome).filter_by(nome=nome).first()
    if riga is None:
        riga = TesoreriaCartaNome(nome=nome[:100])
        db.add(riga)
    riga.piva, riga.utente_id = piva, getattr(utente, "id", None)
    if "scontrino" in body:
        riga.scontrino = bool(body["scontrino"])
    riga.scontrino = bool(riga.scontrino) and piva is not None
    riga.esempio = (body.get("descrizione") or riga.esempio or "")[:300] or None
    db.commit()
    return {"nome_carta": riga.nome, "piva": piva, "scontrino": riga.scontrino}


@router.delete("/carte/nomi")
def dimentica_nome(nome_carta: str, db: Session = Depends(get_db), _=Depends(puo_modificare)):
    n = db.query(TesoreriaCartaNome).filter_by(nome=nome_carta).delete()
    db.commit()
    return {"nome_carta": nome_carta, "eliminati": n}
