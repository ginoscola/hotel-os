"""Tesoreria — estratti conto dei fornitori (v4.43.0). Regole pure in `services/tesoreria_estratto.py`.

- `dati_fornitori(db)`: fornitori (partita IVA delle fatture), pagamenti in banca assegnati, pagate a mano, carta e
  note, letti una volta sola; `righe_fornitore(dati, piva)` costruisce le righe dell'estratto di un fornitore.
- Endpoint: `GET /fornitori` (elenco con saldi), `GET /fornitori/{piva}/estratto?anni=2025,2026`,
  `GET /fornitori/{piva}/estratto/export?formato=`, `PUT /fornitori/{piva}/codice-conto`, `PUT /fornitori/note`,
  `GET|PUT|DELETE /fornitori/movimenti/{id}` (fornitore di un movimento: attuale e proposte per importo, scelta a mano),
  `PUT /fornitori/{piva}/check` (modalità Check: riga barrata a mano), `GET /fornitori/da-assegnare` (pagamenti con nome simile a più fornitori, assegni emessi senza fornitore, addebiti
  Amazon di venditori esterni senza fattura di pari importo).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.revenue import AppConfig
from app.models.tesoreria import (
    TesoreriaAbbinamento, TesoreriaAbbinamentoMovimento, TesoreriaAbbinamentoScadenza, TesoreriaCategoria, TesoreriaConto,
    TesoreriaEstrattoCheck, TesoreriaEstrattoChiusura,
    TesoreriaEstrattoNota, TesoreriaFattura,
    TesoreriaFatturaScadenza, TesoreriaFornitoreBanca, TesoreriaFornitorePiva, TesoreriaMovimento,
    TesoreriaMovimentoFornitore, TesoreriaPagataManuale,
)
from app.routers.corrispettivi_documenti import _risposta_tabella
from app.routers.tesoreria_carte_fornitori import coperta, data_spesa, descrizione_spesa, fatture_candidate
from app.routers.tesoreria_abbinamenti import MovimentoUscita, _uscite_pagamento, fornitori_carta
from app.routers.tesoreria_contanti import contanti_per_fornitore
from app.routers.tesoreria_fatture_stato import _contesto as contesto_fatture
from app.routers.tesoreria_fatture_stato import stato_fatture
from app.routers.tesoreria_scadenzario_report import stato_scadenze
from app.routers.tesoreria_shared import cella_data, cella_importo, euro, puo_modificare, puo_vedere
from app.services.tesoreria_abbinamento import forza_nome, normalizza_nome
from app.services.tesoreria_estratto import (
    GIORNI_SENZA_BANCA, NOMI_ABI, REGOLE, Fornitore, Riga, aggiungi_apertura, aggiungi_chiusure, assegna_marketplace,
    PREFISSO_SCONTRINO, RE_ORDINE_AMAZON, RE_ORDINE_XML, REGOLE_CHECK, TIPI_INTEGRAZIONE, pareggi, assegna_movimenti, contanti_presunti, e_marketplace, e_rimborso,
    estratto, nota_pagamento_senza_fattura, possibili_pagamenti, riga_entrata, riga_movimento, riga_scontrino,
    righe_fattura,
)
from app.services.tesoreria_fatture import PREFISSO_CHIAVE, impronta_da_chiave, omaggio_senza_rivalsa
from app.utils.locale_it import formatta_euro_it

router = APIRouter()

ZERO = Decimal("0.00")
CATEGORIE_NON_FORNITORI = ("Giroconti interni", "Tassa di soggiorno", "F24 imposte e contributi",
                           "Personale – stipendi", "Mutuo – rate e spese", "Mutuo – erogazione")
# caparre e conti resi ai clienti: a un fornitore (con partita IVA: va in contabilità) solo con una prova certa — scelta
# a mano, abbinamento, IBAN delle sue fatture, nome imparato — mai per somiglianza del nome (cesare → CESAR S.P.A.)
CATEGORIE_SOLO_PROVE_CERTE = ("Restituzioni a clienti",)
CHIAVE_APERTURA = "tesoreria_estratti_apertura"     # app_config: data da cui partono gli estratti (gg/mm/aaaa o ISO)
APERTURA_PREDEFINITA = date(2026, 1, 1)             # dati completi solo dal 2026 (decisione dell'utente, 04/12/2026)


def data_apertura(db: Session) -> date:
    """Data da cui partono gli estratti conto: prima, solo consultazione. Modificabile in app_config."""
    riga = db.query(AppConfig).filter(AppConfig.key == CHIAVE_APERTURA).first()
    if riga and riga.value:
        try:
            return date.fromisoformat(riga.value.strip())
        except ValueError:
            pass
    return APERTURA_PREDEFINITA


def _piva(f) -> str:
    return f.cedente_piva or f.cedente_cf or f"ID{f.id}"


def _codice_alias(piva: str) -> str:
    """Codice con cui si salvano i nomi in banca di un fornitore che non ha un codice Passcom."""
    return f"PIVA:{piva}"[:20]


def dati_fornitori(db: Session, oggi: Optional[date] = None) -> dict:
    oggi = oggi or date.today()
    ctx = contesto_fatture(db)                       # fatture caricate una volta sola per i due stati
    sf = stato_fatture(db, oggi, ctx)
    scad = {r["chiave"]: r for r in stato_scadenze(db, oggi, ctx)["scadenze"]}

    codici = {p.piva: p.codice_fornitore for p in db.query(TesoreriaFornitorePiva)}
    piva_di_codice = defaultdict(set)
    for piva, codice in codici.items():
        piva_di_codice[codice].add(piva)

    fornitori, fatture_di = {}, defaultdict(list)
    for r in sorted(sf["righe"], key=lambda r: r["fattura"].data_documento):
        f = r["fattura"]
        piva = _piva(f)
        fornitori.setdefault(piva, Fornitore(piva=piva, nome=f.cedente_denominazione))
        fornitori[piva].nome = f.cedente_denominazione            # l'ultima ragione sociale usata
        fatture_di[piva].append(r)
    for piva, forn in fornitori.items():
        if piva in codici:
            forn.codici.add(codici[piva])
    # fornitori senza codice Passcom (fatture non nell'ultimo scadenzario: Corif, Meta, Canva…): codice per nome, solo
    # se il nome è uno solo da entrambe le parti (BOGHI MARCO prendeva anche Hotel Marconi)
    usati = set(codici.values())
    liberi = {s["codice_fornitore"]: s["fornitore"] for s in scad.values() if s["codice_fornitore"] not in usati}
    per_codice = defaultdict(list)
    for piva, forn in fornitori.items():
        if not forn.codici:
            simili = [c for c, n in liberi.items() if forza_nome(forn.nome, n) == 2]
            if len(simili) == 1:
                per_codice[simili[0]].append(piva)
    for codice, pive in per_codice.items():
        if len(pive) == 1:
            fornitori[pive[0]].codici.add(codice)
    for piva, iban in db.query(TesoreriaFattura.cedente_piva, TesoreriaFatturaScadenza.iban) \
            .join(TesoreriaFattura, TesoreriaFattura.id == TesoreriaFatturaScadenza.fattura_id) \
            .filter(TesoreriaFatturaScadenza.iban.isnot(None)):
        if piva in fornitori:
            fornitori[piva].iban.add(iban.replace(" ", "").upper())
    for codice, nome in db.query(TesoreriaFornitoreBanca.codice_fornitore, TesoreriaFornitoreBanca.nome_banca):
        pive = piva_di_codice.get(codice) or ({codice[5:]} if codice.startswith("PIVA:") else set())
        for piva in pive:
            if piva in fornitori:
                fornitori[piva].alias.add(nome)

    def piva_da_codice(codice: Optional[str]) -> Optional[str]:
        if not codice:
            return None
        if codice.startswith("PIVA:"):
            return codice[5:]
        pive = piva_di_codice.get(codice, set())
        return next(iter(pive)) if len(pive) == 1 else None

    da_abbinamenti = {}
    for mov_id, codice in db.query(TesoreriaAbbinamentoMovimento.movimento_id, TesoreriaAbbinamento.codice_fornitore) \
            .join(TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoMovimento.abbinamento_id) \
            .filter(TesoreriaAbbinamento.stato.in_(("automatico", "confermato"))):
        piva = piva_da_codice(codice)
        if piva:
            da_abbinamenti[mov_id] = piva

    # mai pagamenti di fatture: giroconti verso le società del gruppo (KM DI MARE andava su MARE.A per nome), imposta di
    # soggiorno versata al Comune (un bonifico per hotel), F24, stipendi, mutuo
    escluse = {i for (i,) in db.query(TesoreriaMovimento.id)
               .join(TesoreriaCategoria, TesoreriaCategoria.id == TesoreriaMovimento.categoria_id)
               .filter(TesoreriaCategoria.nome.in_(CATEGORIE_NON_FORNITORI))}
    movimenti = {m.id: m for m in _uscite_pagamento(db, escluse)}
    solo_certi = {i for (i,) in db.query(TesoreriaMovimento.id)
                  .join(TesoreriaCategoria, TesoreriaCategoria.id == TesoreriaMovimento.categoria_id)
                  .filter(TesoreriaCategoria.nome.in_(CATEGORIE_SOLO_PROVE_CERTE))}
    manuali = {m.movimento_id: m.piva for m in db.query(TesoreriaMovimentoFornitore)}
    # uscite assegnate a mano a un fornitore anche se non sono bonifici, Ri.Ba., SDD o assegni (scelta dai Movimenti)
    extra = [i for i, piva in manuali.items() if piva and i not in movimenti]
    if extra:
        for m in db.query(TesoreriaMovimento).join(TesoreriaConto, TesoreriaConto.id == TesoreriaMovimento.conto_id) \
                .filter(TesoreriaMovimento.id.in_(extra), TesoreriaMovimento.importo < 0, TesoreriaConto.tipo == "conto"):
            movimenti[m.id] = MovimentoUscita(id=m.id, data=m.data_contabile, importo=m.importo,
                                              causale_abi=m.causale_abi, controparte=m.controparte,
                                              testo=f"{m.causale or ''} {m.descrizione}")
    assegnati, ambigui = assegna_movimenti(list(fornitori.values()), list(movimenti.values()), manuali, da_abbinamenti,
                                           solo_certi)
    # acquisti Amazon da venditori esterni: al venditore per numero d'ordine o per importo e data. Candidate solo le
    # fatture con un numero d'ordine Amazon nell'XML (venditori italiani e Amazon stessa, che vende anche tramite Amazon
    # Payments) e le integrazioni estere, escluse quelle già pagate con carta (senza filtro proponeva ALD e Aruba)
    ordini = defaultdict(set)
    for impronta, numero in db.execute(text("SELECT impronta, (regexp_matches(xml, :re, 'g'))[1] FROM tesoreria_fatture "
                                            "WHERE xml ~ :re"), {"re": RE_ORDINE_XML}):
        ordini[impronta].add(numero)
    con_ordine = {i for (i,) in db.query(TesoreriaFattura.impronta).filter(TesoreriaFattura.xml.op("~")(RE_ORDINE_AMAZON))}
    tutte = [r["fattura"] for righe in fatture_di.values() for r in righe]
    estere = {f.impronta for f in tutte if f.tipo_documento in TIPI_INTEGRAZIONE}
    candidate = [c for c in fatture_candidate(tutte)
                 if (c.impronta in con_ordine or c.impronta in estere or c.impronta in ordini)
                 and c.impronta not in ctx["carte"]["fatture"]]
    da_amazon, amazon_liberi = assegna_marketplace(
        [m for m in movimenti.values() if m.id not in assegnati and m.id not in manuali and e_marketplace(m)], candidate,
        ordini)
    assegnati.update(da_amazon)

    # soldi che tornano dal fornitore: solo rimborsi riconosciuti dalla causale (o scelti a mano), mai per nome debole
    entrate = [MovimentoUscita(id=m.id, data=m.data_contabile, importo=m.importo, causale_abi=m.causale_abi,
                               controparte=m.controparte, testo=f"{m.causale or ''} {m.descrizione}")
               for m in db.query(TesoreriaMovimento).join(TesoreriaConto, TesoreriaConto.id == TesoreriaMovimento.conto_id)
               .filter(TesoreriaConto.tipo == "conto", TesoreriaMovimento.importo > 0)]
    entrate = [m for m in entrate if m.id in manuali or e_rimborso(m.testo)]
    ass_entrate, _ = assegna_movimenti(list(fornitori.values()), entrate, manuali, {})
    per_id = {m.id: m for m in entrate}
    entrate_di = defaultdict(list)
    for mov_id, (piva, regola) in ass_entrate.items():
        if regola != "nome_debole":
            entrate_di[piva].append((per_id[mov_id], regola))
    apertura = data_apertura(db)
    chiusure = defaultdict(set)
    for piva, anno in db.query(TesoreriaEstrattoChiusura.piva, TesoreriaEstrattoChiusura.anno):
        chiusure[piva].add(anno)

    piva_di_impronta = {r["fattura"].impronta: _piva(r["fattura"]) for r in sf["righe"]}
    pagate = defaultdict(list)
    for p in db.query(TesoreriaPagataManuale):
        piva = (piva_di_impronta.get(impronta_da_chiave(p.chiave)) if p.chiave.startswith(PREFISSO_CHIAVE)
                else piva_da_codice(p.codice_fornitore))
        if piva:
            pagate[piva].append(p)

    carta = set()
    for codice, nome in fornitori_carta(db).items():      # fatture estere: senza codice Passcom, si cerca per nome
        piva = piva_da_codice(codice)
        if piva is None:
            simili = [p for p, f in fornitori.items() if forza_nome(f.nome, nome) == 2]
            piva = simili[0] if len(simili) == 1 else None
        if piva:
            carta.add(piva)
    note = {n.chiave: n.nota for n in db.query(TesoreriaEstrattoNota)}
    contanti = contanti_per_fornitore(db)
    return {"oggi": oggi, "fornitori": fornitori, "fatture_di": fatture_di, "scadenze": scad, "movimenti": movimenti,
            "assegnati": assegnati, "ambigui": ambigui, "manuali": manuali, "pagate": pagate, "carta": carta,
            "note": note, "data_fotografia": sf["data_fotografia"], "contanti": contanti, "entrate": entrate_di,
            "chiusure": chiusure, "apertura": apertura, "carte": ctx["carte"],
            # restituzioni a clienti: mai per nome, né tra i pagamenti "forse di questo fornitore"
            "solo_certi": solo_certi,
            # addebiti Amazon senza fattura del venditore (o con più venditori possibili): {movimento_id: [candidate]}
            "amazon_liberi": amazon_liberi,
            # assegni senza beneficiario e senza fornitore: possibili pagamenti delle fatture "presunte in contanti"
            "assegni_liberi": [m for m in movimenti.values() if NOMI_ABI.get(m.causale_abi) == "Assegno"
                               and m.id not in assegnati and m.id not in ambigui]}


def _note_fattura(r: dict, dati: dict) -> list:
    """Cose da rilevare su una fattura: stato rispetto a Passcom e allo Scadenzario."""
    note = []
    if r["stato"] == "da_registrare":
        note.append("Non ancora registrata dallo studio in Passcom")
    for p in r["passcom"]:
        s = dati["scadenze"].get(p["chiave"])
        if not s:
            continue
        if s["stato"] == "scaduta" and s["aperto"] > 0:
            note.append(f"Scaduta il {s['data_scadenza'].strftime('%d/%m/%Y')}: da pagare {formatta_euro_it(s['aperto'])}")
        elif s["stato"] == "da_confermare":
            note.append("Pagamento in banca da confermare (Scadenzario → Da confermare)")
        if s["non_dovuto"] > 0:
            note.append(f"In Passcom {formatta_euro_it(s['importo_passcom'])}: {formatta_euro_it(s['non_dovuto'])} "
                        "da far chiudere allo studio")
    return note


GIORNI_ASSEGNO = 60      # assegno di pari importo vicino a una fattura presunta pagata in contanti


def righe_fornitore(dati: dict, piva: str) -> list:
    righe = []
    pagamenti = [riga_movimento(dati["movimenti"][m], regola)
                 for m, (p, regola) in dati["assegnati"].items() if p == piva]
    # scadenze già pagate in contanti (Cassa) o a mano: niente contanti presunti
    pagate_chiavi = {s.chiave for c in dati["contanti"].get(piva, []) for s in c["scadenze"]} \
        | {p.chiave for p in dati["pagate"].get(piva, [])}
    for r in dati["fatture_di"].get(piva, []):
        f = r["fattura"]
        nuove = righe_fattura(f, abs(r["da_pagare"]), omaggio_senza_rivalsa(f))
        if nuove and nuove[0].tipo == "fattura" and not f.autofattura:
            nuove[0].note.extend(_note_fattura(r, dati))
        righe.extend(nuove)
        in_banca = any(abs((m.data - f.data_documento).days) <= GIORNI_SENZA_BANCA for m in pagamenti)
        dovuto = (nuove[0].avere - sum((x.dare for x in nuove if x.tipo == "non_dovuto"), ZERO)) \
            if nuove and nuove[0].tipo == "fattura" else ZERO
        pagata_con_spesa = f.impronta in dati["carte"]["fatture"]
        if (piva in dati["carta"] and nuove and nuove[0].avere > 0 and not in_banca and not pagata_con_spesa
                and not coperta(dati["carte"]["copertura"], data_spesa(f))):
            # "carta presunta" solo dove non ci sono gli estratti delle carte importati (es. prima del 07/01/2026)
            righe.append(Riga(f"K:{f.impronta}", f.data_documento, "carta",
                              "Pagata con carta di credito (fornitore pagato sempre con carta)", dare=dovuto,
                              fattura_id=f.id))
        elif nuove and not f.autofattura and f.data_documento < dati["apertura"]:
            # dall'apertura i contanti sono tutti registrati in Cassa: niente presunti
            chiavi = {x.chiave for x in r["rate"]} | {p["chiave"] for p in r["passcom"]}
            presunta = contanti_presunti(f, dovuto, r["rate"], r["stato"] == "chiusa", bool(chiavi & pagate_chiavi),
                                         in_banca)
            if presunta:
                assegni = [m for m in dati["assegni_liberi"] if -m.importo == dovuto
                           and abs((m.data - f.data_documento).days) <= GIORNI_ASSEGNO]
                if assegni:
                    presunta.descrizione += (f" – oppure l'assegno del {assegni[0].data.strftime('%d/%m/%Y')} di pari "
                                             "importo, senza beneficiario in banca")
                righe.append(presunta)
    righe.extend(pagamenti)
    for s, a, _codice, nome_conto in dati["carte"]["per_piva"].get(piva, []):
        righe.append(Riga(f"S:{s.id}", s.data_operazione, "carta", descrizione_spesa(s, nome_conto),
                          dare=s.importo if s.importo > 0 else ZERO, avere=-s.importo if s.importo < 0 else ZERO,
                          regola=f"carta_{a.regola}"))
        if a.scontrino:
            righe.append(riga_scontrino(righe[-1]))
    righe.extend(riga_entrata(m, regola) for m, regola in dati["entrate"].get(piva, []))
    for c in dati["contanti"].get(piva, []):
        numeri = ", ".join(s.numero_documento or "" for s in c["scadenze"])
        riga = Riga(f"C:{c['cassa_id']}", c["data"], "contanti",
                    f"Pagamento in contanti del {c['data'].strftime('%d/%m/%Y')} (Cassa)"
                    + (f" – ft {numeri}" if numeri else "") + (f" – {c['nota']}" if c["nota"] else ""),
                    dare=c["importo"])
        totale = sum((s.importo for s in c["scadenze"]), ZERO)
        if c.get("scontrino"):
            righe.append(riga_scontrino(riga))
        elif not c["scadenze"]:
            riga.note.append("Non collegato a fatture")
        elif abs(totale - c["importo"]) > Decimal("0.01"):
            riga.note.append(f"Fatture collegate per {formatta_euro_it(totale)}: differenza "
                             f"{formatta_euro_it(c['importo'] - totale)}")
        righe.append(riga)
    for p in dati["pagate"].get(piva, []):
        giorno = p.data_pagamento or p.data_scadenza
        righe.append(Riga(f"P:{p.chiave}", giorno, "manuale",
                          f"Pagata a mano – {p.numero_documento or ''} {('(' + p.nota + ')') if p.nota else ''}".strip(" –"),
                          dare=p.importo, note=["Pagamento fuori dal conto corrente (segnato a mano)"]))
    nota_pagamento_senza_fattura(righe)
    apertura = dati["apertura"]
    forn = dati["fornitori"].get(piva)
    codici = forn.codici if forn else set()
    aperte = [(s["numero_documento"], s["aperto"]) for s in dati["scadenze"].values()
              if s["codice_fornitore"] in codici and s["data_documento"] and s["data_documento"] < apertura
              and not s["pareggio"] and s["aperto"]]
    aggiungi_apertura(righe, apertura, aperte)
    # il flag per anno vale solo dopo l'anno dell'apertura (prima c'è già la riga di apertura)
    aggiungi_chiusure(righe, {a for a in dati["chiusure"].get(piva, set()) if a > apertura.year})
    return righe


def _riga_json(r: Riga, saldo: Decimal, note_manuali: dict, check: Optional[dict] = None,
               con_scontrino: frozenset = frozenset()) -> dict:
    check = check or {}
    return {"check": check.get(r.chiave), "chiave": r.chiave, "data": r.data, "tipo": r.tipo, "descrizione": r.descrizione, "dare": euro(r.dare),
            "avere": euro(r.avere), "saldo": euro(saldo), "note": r.note, "nota_manuale": note_manuali.get(r.chiave),
            "fattura_id": r.fattura_id, "movimento_id": r.movimento_id, "prima_apertura": r.prima_apertura,
            "spesa_id": int(r.chiave[2:]) if r.chiave.startswith("S:") else None,       # spesa con carta
            "con_scontrino": r.chiave in con_scontrino,       # pagamento documentato da scontrino
            "collegato_con": REGOLE.get(r.regola) if r.regola else None}


def _fornitore_o_404(dati: dict, piva: str) -> Fornitore:
    forn = dati["fornitori"].get(piva)
    if forn is None:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    return forn


def _anni(anni: Optional[str], disponibili: list) -> list:
    if not anni:
        return disponibili[-1:] or [date.today().year]
    try:
        return sorted({int(a) for a in anni.split(",") if a.strip()})
    except ValueError:
        raise HTTPException(400, "Anni non validi (es. 2025,2026)")


def _estratto_fornitore(db: Session, piva: str, anni: Optional[str]) -> dict:
    dati = dati_fornitori(db)
    forn = _fornitore_o_404(dati, piva)
    righe = righe_fornitore(dati, piva)
    tutto = estratto(righe, [])
    est = estratto(righe, _anni(anni, tutto["anni_disponibili"]))
    check = stato_check(db, dati, piva, righe)
    con_scontrino = frozenset(r.chiave[len(PREFISSO_SCONTRINO):] for r in righe if r.tipo == "scontrino")
    codice = next(iter(forn.codici), None)
    da_assegnare = [{"movimento_id": m, "data": dati["movimenti"][m].data, "importo": euro(-dati["movimenti"][m].importo),
                     "controparte": dati["movimenti"][m].controparte,
                     "descrizione": dati["movimenti"][m].testo.strip()[:160],
                     "fornitori": [{"piva": p, "nome": dati["fornitori"][p].nome} for p in pive]}
                    for m, pive in dati["ambigui"].items() if piva in pive]
    passcom = _passcom(dati, forn)
    possibili = [{"nome_banca": g["nome"], "controparte": g["controparte"], "n": len(g["movimenti"]),
                  "movimenti": [m.id for m in g["movimenti"]],
                  "importo": euro(-sum((m.importo for m in g["movimenti"]), ZERO)),
                  "dal": min(m.data for m in g["movimenti"]), "al": max(m.data for m in g["movimenti"])}
                 for g in possibili_pagamenti(forn, [m for m in dati["movimenti"].values() if m.id not in dati["solo_certi"]],
                                              dati["assegnati"],
                                              dati["ambigui"], dati["manuali"])]
    return {
        "piva": forn.piva, "nome": forn.nome, "codice_conto": codice, "anni_disponibili": tutto["anni_disponibili"],
        "saldo": euro(tutto["saldo"]), "passcom": passcom, "data_fotografia": dati["data_fotografia"],
        "anni_chiusi": sorted(dati["chiusure"].get(piva, set())), "apertura": dati["apertura"],
        "anni": [{"anno": b["anno"], "prima_apertura": b["anno"] < dati["apertura"].year,
                  "chiusura_possibile": b["anno"] > dati["apertura"].year, "chiusura_precedente": b["anno"] in dati["chiusure"].get(piva, set()),
                  "saldo_iniziale": euro(b["saldo_iniziale"]), "dare": euro(b["dare"]),
                  "avere": euro(b["avere"]), "saldo_finale": euro(b["saldo_finale"]),
                  "righe": [_riga_json(r, s, dati["note"], check, con_scontrino) for r, s in b["righe"]]} for b in est["anni"]],
        "da_assegnare": sorted(da_assegnare, key=lambda x: x["data"], reverse=True),
        "possibili": possibili,
        "note_generali": _note_generali(tutto["saldo"], passcom),
        "check": riepilogo_check(righe, check),
    }


def collegamenti_certi(db: Session, dati: dict, piva: str) -> dict:
    """{chiave riga di pagamento: {fattura_id}} dai collegamenti già noti: abbinamento con le scadenze (Passcom o rate
    XML), spesa con carta che paga la fattura, contanti della Cassa, pagata a mano."""
    fattura_di_chiave, id_di_impronta = {}, {}
    for r in dati["fatture_di"].get(piva, []):
        f = r["fattura"]
        id_di_impronta[f.impronta] = f.id
        for c in [p["chiave"] for p in r["passcom"]] + [x.chiave for x in r["rate"]]:
            fattura_di_chiave[c] = f.id
    certi = defaultdict(set)
    movimenti = [m for m, (p, regola) in dati["assegnati"].items() if p == piva and regola == "abbinamento"]
    if movimenti:
        for mov_id, chiave in db.query(TesoreriaAbbinamentoMovimento.movimento_id, TesoreriaAbbinamentoScadenza.chiave) \
                .join(TesoreriaAbbinamentoScadenza,
                      TesoreriaAbbinamentoScadenza.abbinamento_id == TesoreriaAbbinamentoMovimento.abbinamento_id) \
                .join(TesoreriaAbbinamento, TesoreriaAbbinamento.id == TesoreriaAbbinamentoMovimento.abbinamento_id) \
                .filter(TesoreriaAbbinamentoMovimento.movimento_id.in_(movimenti),
                        TesoreriaAbbinamento.stato.in_(("automatico", "confermato"))):
            if chiave in fattura_di_chiave:
                certi[f"M:{mov_id}"].add(fattura_di_chiave[chiave])
    for impronta, spesa in dati["carte"]["fatture"].items():
        if impronta in id_di_impronta:
            certi[f"S:{spesa.id}"].add(id_di_impronta[impronta])
    for s, a, _codice, _nome in dati["carte"]["per_piva"].get(piva, []):
        if a.scontrino:
            certi[f"S:{s.id}"].add(f"{PREFISSO_SCONTRINO}S:{s.id}")
    for c in dati["contanti"].get(piva, []):
        if c.get("scontrino"):
            certi[f"C:{c['cassa_id']}"].add(f"{PREFISSO_SCONTRINO}C:{c['cassa_id']}")
        certi[f"C:{c['cassa_id']}"] |= {fattura_di_chiave[s.chiave] for s in c["scadenze"] if s.chiave in fattura_di_chiave}
    for p in dati["pagate"].get(piva, []):
        if p.chiave in fattura_di_chiave:
            certi[f"P:{p.chiave}"].add(fattura_di_chiave[p.chiave])
    return certi


def stato_check(db: Session, dati: dict, piva: str, righe: list) -> dict:
    """{chiave riga: {barrata, gruppo, regola, manuale}} per la modalità Check: pareggi automatici, poi le scelte a mano
    (barrata a mano o tolta dal pareggio)."""
    automatici = pareggi(righe, collegamenti_certi(db, dati, piva))
    manuali = {c.chiave: c.barrata for c in db.query(TesoreriaEstrattoCheck).filter(TesoreriaEstrattoCheck.piva == piva)}
    out = {}
    for r in righe:
        if r.prima_apertura or r.tipo == "chiusura":
            continue
        gruppo, regola = automatici.get(r.chiave, (None, None))
        barrata = manuali.get(r.chiave, gruppo is not None)
        out[r.chiave] = {"barrata": barrata, "gruppo": gruppo if barrata else None,
                         "regola": REGOLE_CHECK["manuale"] if r.chiave in manuali and barrata
                         else (REGOLE_CHECK.get(regola) if barrata else None),
                         "manuale": r.chiave in manuali}
    return out


def riepilogo_check(righe: list, check: dict) -> dict:
    """Cosa resta da mettere a posto: righe non barrate dall'apertura e la loro somma (Avere − Dare)."""
    restano = [r for r in righe if r.chiave in check and not check[r.chiave]["barrata"]]
    return {"n_da_sistemare": len(restano), "da_sistemare": euro(sum((r.avere - r.dare for r in restano), ZERO)),
            "n_barrate": sum(1 for v in check.values() if v["barrata"])}


def _passcom(dati: dict, forn: Fornitore) -> Optional[dict]:
    """Aperto per lo studio (fotografia corrente): fatture aperte − pareggi del codice del fornitore."""
    if not forn.codici:
        return None
    righe = [s for s in dati["scadenze"].values() if s["codice_fornitore"] in forn.codici]
    if not righe:
        return {"aperto": 0.0, "n_scadenze": 0}
    return {"aperto": euro(sum((s["importo_passcom"] for s in righe), ZERO)), "n_scadenze": len(righe)}


def _note_generali(saldo: Decimal, passcom: Optional[dict]) -> list:
    note = []
    if passcom is not None and abs(Decimal(str(passcom["aperto"])) - saldo) > 1:
        note.append(f"Saldo ricostruito {formatta_euro_it(saldo)}, aperto in Passcom "
                    f"{formatta_euro_it(Decimal(str(passcom['aperto'])))}: verificare le differenze con lo studio")
    return note


# ── Endpoint ────────────────────────────────────────────────────────────────────

@router.get("/fornitori")
def elenco_fornitori(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    dati = dati_fornitori(db)
    out = []
    for piva, forn in dati["fornitori"].items():
        tutte = righe_fornitore(dati, piva)
        if not tutte:
            continue
        righe = [r for r in tutte if not r.prima_apertura]       # Dare/Avere/note dall'apertura (il saldo è lo stesso)
        if not righe:
            righe = tutte
        out.append({
            "piva": piva, "nome": forn.nome, "codice_conto": next(iter(forn.codici), None),
            "n_fatture": sum(1 for r in righe if r.tipo == "fattura"),
            "avere": euro(sum((r.avere for r in righe), ZERO)), "dare": euro(sum((r.dare for r in righe), ZERO)),
            "saldo": euro(sum((r.avere - r.dare for r in righe), ZERO)),
            "ultima_data": max(r.data for r in tutte), "anni": sorted({r.data.year for r in tutte}),
            "n_note": sum(1 for r in righe if r.note),
            "n_da_assegnare": sum(1 for pive in dati["ambigui"].values() if piva in pive),
        })
    out.sort(key=lambda x: x["nome"].lower())
    return {"fornitori": out, "n_da_assegnare": len(dati["ambigui"]) + len(assegni_da_assegnare(dati))
            + len(amazon_da_assegnare(dati)),
            "n_carte_da_assegnare": sum(1 for _s, a, _c, _n in dati["carte"]["spese"] if a.regola is None)}


GIORNI_PROPOSTA = 120     # fattura (o nota di credito) di pari importo così vicina: fornitore proposto per un movimento


def proposte_per_importo(dati: dict, importo: Decimal, giorno: date) -> list:
    """Fornitori con una fattura (uscita) o una nota di credito (entrata) di pari importo entro GIORNI_PROPOSTA giorni:
    [{piva, nome, motivo}], dalla più vicina. Solo una proposta: la banca non dice a chi va un assegno."""
    entrata, valore = importo > 0, abs(importo)
    trovate = []
    for piva, righe in dati["fatture_di"].items():
        if piva not in dati["fornitori"]:
            continue
        for r in righe:
            f = r["fattura"]
            if f.autofattura or bool(f.nota_credito) != entrata:
                continue
            distanza = abs((f.data_documento - giorno).days)
            importi = {f.totale, abs(r["da_pagare"])} | ({f.totale - f.ritenuta} if f.ritenuta else set())
            if distanza <= GIORNI_PROPOSTA and valore in importi:
                trovate.append((distanza, piva, f"{'Nota di credito' if entrata else 'Fattura'} {f.numero} del "
                                                f"{f.data_documento.strftime('%d/%m/%Y')}"))
    out, visti = [], set()
    for _d, piva, motivo in sorted(trovate, key=lambda t: t[0]):
        if piva not in visti:
            visti.add(piva)
            out.append({"piva": piva, "nome": dati["fornitori"][piva].nome, "motivo": motivo})
    return out


def elenco_per_scelta(dati: dict) -> list:
    return [{"piva": p, "nome": f.nome} for p, f in sorted(dati["fornitori"].items(), key=lambda x: x[1].nome.lower())]


def assegni_da_assegnare(dati: dict) -> list:
    """Assegni emessi dall'apertura degli estratti senza fornitore (la banca non riporta il beneficiario) e non
    segnati "di nessun fornitore"."""
    return [m for m in dati["assegni_liberi"] if m.data >= dati["apertura"] and m.id not in dati["manuali"]]


def amazon_da_assegnare(dati: dict) -> list:
    """Addebiti Amazon di venditori esterni dall'apertura degli estratti senza venditore: [(movimento, proposte)]."""
    out = []
    for mov_id, candidate in dati["amazon_liberi"].items():
        m = dati["movimenti"][mov_id]
        if m.data < dati["apertura"]:
            continue
        proposte, visti = [], set()
        for c in candidate:
            if c.piva in dati["fornitori"] and c.piva not in visti:
                visti.add(c.piva)
                proposte.append({"piva": c.piva, "nome": dati["fornitori"][c.piva].nome,
                                 "motivo": f"Fattura {c.numero} del {c.data.strftime('%d/%m/%Y')}"})
        out.append((m, proposte))
    return out


@router.get("/fornitori/da-assegnare")
def pagamenti_da_assegnare(db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Da scegliere a mano: pagamenti in banca con un nome simile a più fornitori (`tipo` ambiguo), assegni emessi
    senza fornitore (`tipo` assegno) e addebiti Amazon senza venditore (`tipo` amazon), questi due con i fornitori
    proposti per importo. `fornitori`: tutti, per la tendina."""
    dati = dati_fornitori(db)

    def riga(m, tipo, candidati):
        return {"movimento_id": m.id, "tipo": tipo, "data": m.data, "importo": euro(-m.importo),
                "controparte": m.controparte, "descrizione": m.testo.strip()[:160], "fornitori": candidati}
    out = [riga(dati["movimenti"][m], "ambiguo", [{"piva": p, "nome": dati["fornitori"][p].nome, "motivo": None}
                                                  for p in pive])
           for m, pive in dati["ambigui"].items()]
    out += [riga(m, "assegno", proposte_per_importo(dati, m.importo, m.data)) for m in assegni_da_assegnare(dati)]
    out += [riga(m, "amazon", proposte) for m, proposte in amazon_da_assegnare(dati)]
    return {"righe": sorted(out, key=lambda x: x["data"], reverse=True), "fornitori": elenco_per_scelta(dati)}


@router.get("/fornitori/movimenti/{movimento_id}")
def fornitore_del_movimento(movimento_id: int, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    """Fornitore di un movimento in banca nell'estratto conto (attuale e come è stato scelto), fornitori proposti per
    importo e l'elenco completo, per la scheda Movimenti."""
    mov = db.get(TesoreriaMovimento, movimento_id)
    if mov is None:
        raise HTTPException(404, "Movimento non trovato")
    dati = dati_fornitori(db)
    piva = regola = None
    if movimento_id in dati["assegnati"]:
        piva, regola = dati["assegnati"][movimento_id]
    else:
        for p, lista in dati["entrate"].items():
            for m, reg in lista:
                if m.id == movimento_id:
                    piva, regola = p, reg
    manuale = movimento_id in dati["manuali"]
    return {
        "movimento_id": movimento_id, "entrata": mov.importo > 0,
        "attuale": ({"piva": piva, "nome": dati["fornitori"][piva].nome, "come": REGOLE.get(regola, regola)}
                    if piva and piva in dati["fornitori"] else None),
        "manuale": manuale, "nessuno": manuale and dati["manuali"][movimento_id] is None,
        "ambiguo_tra": [{"piva": p, "nome": dati["fornitori"][p].nome} for p in dati["ambigui"].get(movimento_id, [])],
        "proposte": (next((pr for m, pr in amazon_da_assegnare(dati) if m.id == movimento_id), None)
                     or proposte_per_importo(dati, mov.importo, mov.data_contabile)),
        "fornitori": elenco_per_scelta(dati),
    }


@router.get("/fornitori/{piva}/estratto")
def estratto_fornitore(piva: str, anni: Optional[str] = None, db: Session = Depends(get_db), _=Depends(puo_vedere)):
    return _estratto_fornitore(db, piva, anni)


@router.get("/fornitori/{piva}/estratto/export")
def export_estratto(piva: str, anni: Optional[str] = None, formato: str = Query("xlsx", pattern="^(xlsx|csv|pdf)$"),
                    db: Session = Depends(get_db), _=Depends(puo_vedere)):
    e = _estratto_fornitore(db, piva, anni)
    corpo = []
    for b in e["anni"]:
        corpo.append([cella_data(date(b["anno"], 1, 1)), f"Saldo iniziale {b['anno']}", "", "",
                      cella_importo(b["saldo_iniziale"], formato), ""])
        for r in b["righe"]:
            note = r["note"] + ([r["nota_manuale"]] if r["nota_manuale"] else [])
            corpo.append([cella_data(r["data"]), r["descrizione"],
                          cella_importo(r["dare"], formato) if r["dare"] else "",
                          cella_importo(r["avere"], formato) if r["avere"] else "",
                          cella_importo(r["saldo"], formato), " · ".join(note)])
        corpo.append(["", f"Totali {b['anno']}", cella_importo(b["dare"], formato), cella_importo(b["avere"], formato),
                      cella_importo(b["saldo_finale"], formato), ""])
    anni_testo = ", ".join(str(b["anno"]) for b in e["anni"])
    conto = f" – conto {e['codice_conto']}" if e["codice_conto"] else ""
    titolo = f"Estratto conto {e['nome']} – P.IVA {e['piva']}{conto} – {anni_testo}"
    return _risposta_tabella(formato, f"estratto_conto_{e['piva']}_{anni_testo.replace(', ', '_')}", titolo,
                             ["Data", "Descrizione", "Dare", "Avere", "Saldo", "Note"], corpo,
                             larghezze_pdf=[9, 36, 10, 10, 10, 25], numeriche_pdf=(2, 3, 4))


@router.put("/fornitori/{piva}/codice-conto")
def salva_codice_conto(piva: str, body: dict = Body(...), db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """Codice del conto del fornitore nella contabilità dello studio (es. 601.02125), per chi non è ancora in
    Passcom. Viene sostituito da quello di Passcom quando la fattura compare nello scadenzario."""
    codice = (body.get("codice") or "").strip()
    nome = db.query(TesoreriaFattura.cedente_denominazione).filter(TesoreriaFattura.cedente_piva == piva) \
        .order_by(TesoreriaFattura.data_documento.desc()).limit(1).scalar()
    if nome is None:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    if len(codice) > 20:
        raise HTTPException(400, "Codice conto troppo lungo (massimo 20 caratteri)")
    riga = db.query(TesoreriaFornitorePiva).filter(TesoreriaFornitorePiva.piva == piva).first()
    if not codice:
        if riga:
            db.delete(riga)
    elif riga:
        riga.codice_fornitore = codice
    else:
        db.add(TesoreriaFornitorePiva(piva=piva, codice_fornitore=codice, fornitore=nome))
    db.commit()
    return {"piva": piva, "codice_conto": codice or None}


@router.put("/fornitori/{piva}/chiusura/{anno}")
def salva_chiusura(piva: str, anno: int, body: dict = Body(...), db: Session = Depends(get_db),
                   utente=Depends(puo_modificare)):
    """`{chiusa: true}`: l'anno riparte da zero, il saldo degli anni precedenti è considerato chiuso; false lo toglie."""
    if not 2000 <= anno <= 2100:
        raise HTTPException(400, "Anno non valido")
    if db.query(TesoreriaFattura.id).filter(or_(TesoreriaFattura.cedente_piva == piva,
                                                TesoreriaFattura.cedente_cf == piva)).first() is None:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    riga = db.query(TesoreriaEstrattoChiusura).filter(TesoreriaEstrattoChiusura.piva == piva,
                                                      TesoreriaEstrattoChiusura.anno == anno).first()
    if body.get("chiusa") and riga is None:
        db.add(TesoreriaEstrattoChiusura(piva=piva, anno=anno, utente_id=getattr(utente, "id", None)))
    elif not body.get("chiusa") and riga is not None:
        db.delete(riga)
    db.commit()
    return {"piva": piva, "anno": anno, "chiusa": bool(body.get("chiusa"))}


@router.put("/fornitori/note")
def salva_nota(body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Nota scritta a mano su una riga dell'estratto (`{chiave, piva, nota}`; nota vuota = cancellata)."""
    chiave, piva, nota = (body.get("chiave") or "").strip(), (body.get("piva") or "").strip(), (body.get("nota") or "").strip()
    if not chiave or not piva:
        raise HTTPException(400, "Riga o fornitore mancante")
    if len(chiave) > 200:
        raise HTTPException(400, "Chiave della riga non valida")
    riga = db.query(TesoreriaEstrattoNota).filter(TesoreriaEstrattoNota.chiave == chiave).first()
    if not nota:
        if riga:
            db.delete(riga)
    elif riga:
        riga.nota, riga.utente_id = nota, getattr(utente, "id", None)
    else:
        db.add(TesoreriaEstrattoNota(chiave=chiave, piva=piva, nota=nota, utente_id=getattr(utente, "id", None)))
    db.commit()
    return {"chiave": chiave, "nota": nota or None}


@router.put("/fornitori/{piva}/check")
def salva_check(piva: str, body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Modalità Check: riga barrata a mano (`{chiave, barrata: true}`), tolta dal pareggio automatico (`false`) o
    tornata all'automatico (`null`)."""
    chiave = (body.get("chiave") or "").strip()
    if not chiave or len(chiave) > 200:
        raise HTTPException(400, "Riga non valida")
    barrata = body.get("barrata")
    if barrata is not None and not isinstance(barrata, bool):
        raise HTTPException(400, "barrata deve essere true, false o null")
    riga = db.query(TesoreriaEstrattoCheck).filter(TesoreriaEstrattoCheck.piva == piva,
                                                   TesoreriaEstrattoCheck.chiave == chiave).first()
    if barrata is None:
        if riga:
            db.delete(riga)
    elif riga:
        riga.barrata, riga.utente_id = barrata, getattr(utente, "id", None)
    else:
        db.add(TesoreriaEstrattoCheck(piva=piva, chiave=chiave, barrata=barrata, utente_id=getattr(utente, "id", None)))
    db.commit()
    return {"chiave": chiave, "barrata": barrata}


@router.put("/fornitori/movimenti/{movimento_id}")
def assegna_movimento(movimento_id: int, body: dict = Body(...), db: Session = Depends(get_db),
                      utente=Depends(puo_modificare)):
    """Fornitore di un pagamento in banca scelto a mano (`{piva}`; null = di nessun fornitore). Il nome in banca viene
    imparato per i pagamenti successivi."""
    mov = db.get(TesoreriaMovimento, movimento_id)
    if mov is None:
        raise HTTPException(404, "Movimento non trovato")
    piva = body.get("piva") or None
    if piva:
        codice = db.query(TesoreriaFornitorePiva.codice_fornitore).filter(TesoreriaFornitorePiva.piva == piva).scalar()
        esiste = db.query(TesoreriaFattura.id).filter(TesoreriaFattura.cedente_piva == piva).first()
        if esiste is None:
            raise HTTPException(404, "Fornitore senza fatture elettroniche")
        # nome in banca imparato solo dai pagamenti: un'entrata (giroconto, versamento) ha spesso il nome di chi versa
        nome = normalizza_nome(mov.controparte) if mov.importo < 0 else ""
        codice = codice or _codice_alias(piva)
        if nome and not db.query(TesoreriaFornitoreBanca).filter(
                TesoreriaFornitoreBanca.codice_fornitore == codice, TesoreriaFornitoreBanca.nome_banca == nome).first():
            db.add(TesoreriaFornitoreBanca(codice_fornitore=codice, nome_banca=nome, nome_originale=mov.controparte))
    riga = db.query(TesoreriaMovimentoFornitore).filter(TesoreriaMovimentoFornitore.movimento_id == movimento_id).first()
    if riga:
        riga.piva, riga.utente_id = piva, getattr(utente, "id", None)
    else:
        db.add(TesoreriaMovimentoFornitore(movimento_id=movimento_id, piva=piva, utente_id=getattr(utente, "id", None)))
    db.commit()
    return {"movimento_id": movimento_id, "piva": piva}


@router.post("/fornitori/{piva}/non-suoi")
def non_suoi(piva: str, body: dict = Body(...), db: Session = Depends(get_db), utente=Depends(puo_modificare)):
    """Pagamenti proposti come "forse di questo fornitore" che non lo sono (`{movimenti: [id], categoria_id?}`): di
    nessun fornitore (come «Non è suo»: non più proposti in nessun estratto) e, se data, con la categoria scelta a mano
    (es. «Restituzioni a clienti» per caparre e conti resi)."""
    from app.routers.tesoreria_movimenti import aggiorna_movimento
    ids = list(dict.fromkeys(int(i) for i in body.get("movimenti") or []))
    trovati = {m.id: m for m in db.query(TesoreriaMovimento).filter(TesoreriaMovimento.id.in_(ids))} if ids else {}
    if not ids or len(trovati) != len(ids):
        raise HTTPException(404, "Movimento non trovato")
    if any(m.importo >= 0 for m in trovati.values()):
        raise HTTPException(400, "Solo pagamenti (uscite)")
    categoria_id = body.get("categoria_id")
    if categoria_id:
        cat = db.get(TesoreriaCategoria, categoria_id)
        if cat is None or cat.tipo != "uscita":
            raise HTTPException(400, "Categoria di uscita non trovata")
    for i in ids:
        if categoria_id:
            aggiorna_movimento(i, {"categoria_id": categoria_id}, db, utente)
        assegna_movimento(i, {"piva": None}, db, utente)
    return {"piva": piva, "movimenti": ids, "categoria_id": categoria_id}


@router.post("/fornitori/{piva}/nome-banca")
def impara_nome_banca(piva: str, body: dict = Body(...), db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """Il nome in banca `{nome_banca}` (normalizzato) è di questo fornitore: tutti i pagamenti con quel nome gli vanno."""
    nome = normalizza_nome(body.get("nome_banca"))
    if not nome:
        raise HTTPException(400, "Nome in banca mancante")
    if db.query(TesoreriaFattura.id).filter(TesoreriaFattura.cedente_piva == piva).first() is None:
        raise HTTPException(404, "Fornitore senza fatture elettroniche")
    codice = db.query(TesoreriaFornitorePiva.codice_fornitore).filter(TesoreriaFornitorePiva.piva == piva).scalar() \
        or _codice_alias(piva)
    if not db.query(TesoreriaFornitoreBanca).filter(TesoreriaFornitoreBanca.codice_fornitore == codice,
                                                    TesoreriaFornitoreBanca.nome_banca == nome).first():
        db.add(TesoreriaFornitoreBanca(codice_fornitore=codice, nome_banca=nome, nome_originale=body.get("nome_banca")))
        db.commit()
    return {"piva": piva, "nome_banca": nome}


@router.delete("/fornitori/movimenti/{movimento_id}")
def togli_assegnazione(movimento_id: int, db: Session = Depends(get_db), _=Depends(puo_modificare)):
    """Torna all'assegnazione automatica."""
    db.query(TesoreriaMovimentoFornitore).filter(TesoreriaMovimentoFornitore.movimento_id == movimento_id).delete()
    db.commit()
    return {"movimento_id": movimento_id}
