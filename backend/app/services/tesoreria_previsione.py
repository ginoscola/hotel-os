"""Tesoreria — motore della previsione di cassa (Fase 3, blocco C). Solo calcoli, nessun accesso al DB.

Entrate del mese = entrate in banca dello stesso mese di riferimento × fattore (Budget dell'anno ÷ ricavi dell'anno
prima): il Budget dice quanto si fattura, lo storico della banca quando arrivano i soldi (caparre comprese).
Rettifica caparre (Fase 4a): per ogni mese di arrivo, caparre già in banca oggi − caparre che l'anno prima erano in
banca alla stessa data (× fattore): se si è avanti la differenza è incasso anticipato e si toglie dalle entrate del
mese di arrivo (indietro: si aggiunge). Il totale della stagione resta quello del Budget, cambia solo quando arriva.
Uscite certe = impegni + scadenzario. Uscite stimate = stesso mese di riferimento per categoria, senza straordinari,
con la crescita del gruppo, meno ciò che è già tra le certe o già pagato nel mese in corso.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from app.services.tesoreria_report import anno_di, etichetta_anno

ZERO = Decimal(0)
UNO = Decimal(1)
CENTO = Decimal(100)
GIORNI_CASSA_LIBERA = 90
PESI_ANNI = (2, 1)          # uscite stimate: media dell'ultimo anno solare intero (peso 2) e di quello prima (peso 1)
MESI_PREVISTI_MAX = 2       # l'anno in corso vale come anno intero se ne mancano al massimo 2 mesi (novembre–dicembre)

# Categoria → gruppo di stima. Fuori dall'elenco: coperte da impegni (affitti, f24, tassa_soggiorno, mutuo_rate,
# assicurazioni), non operative, e compensi dei soci (decisi ogni anno in Admin, entrano come impegni).
GRUPPI_STIMA = {
    "fornitori_riba": "fornitori", "fornitori_bonifici": "fornitori", "fornitori_sdd": "fornitori", "assegni": "fornitori",
    "personale": "personale", "utenze": "utenze", "ota_marketing": "marketing", "carte": "carte",
    "spiagge": "altre", "auto": "altre", "banca": "altre",
    "restituzioni_clienti": "altre",     # caparre rese (~15.000 €/anno): fino a v4.51.3 erano in fornitori_bonifici
}
GRUPPI_CRESCITA = ("fornitori", "marketing", "carte", "personale", "utenze", "altre")
CATEGORIE_DA_SCADENZARIO = {"fornitori"}
SCENARI = ("pessimista", "realista", "ottimista")
GRUPPO_STRAORDINARIE = "interventi"   # spese straordinarie (Admin → Spese straordinarie): fuori dalla linea "solo ordinarie"
TIPI_FISCO = {"f24_dipendenti", "iva", "ires", "irap", "tari", "tributo_fisso", "tassa_soggiorno"}


def parametri_default() -> dict:
    return {
        # % di crescita sull'anno di riferimento; None = come il Budget
        "crescita": {"fornitori": None, "marketing": None, "carte": None, "personale": 0, "utenze": 0, "altre": 0},
        "scenari": {
            "pessimista": {"incassi_pct": -10, "uscite_stimate_pct": 5},
            "realista": {"incassi_pct": 0, "uscite_stimate_pct": 0},
            "ottimista": {"incassi_pct": 5, "uscite_stimate_pct": 0},
        },
    }


def mesi_tra(da: date, a: date) -> list:
    out, (y, m) = [], (da.year, da.month)
    while (y, m) <= (a.year, a.month):
        out.append((y, m))
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    return out


def fine_mese(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def anno_riferimento(y: int, m: int, oggi: date, presenti: set) -> Optional[int]:
    """Ultimo anno prima di `y` con quel mese già concluso e con dati."""
    for rif in range(y - 1, y - 4, -1):
        if fine_mese(rif, m) < oggi and (rif, m) in presenti:
            return rif
    return None


def anni_riferimento_uscite(y: int, oggi: date, presenti: set) -> list:
    """Anni solari interi da cui stimare le uscite di tutto l'anno `y`, dal più recente, al massimo len(PESI_ANNI).
    Stessi anni per tutti i mesi: se i pagamenti scivolano da un mese all'altro (Ri.Ba. di fine ottobre addebitate a
    novembre) il totale dell'anno resta giusto. Intero = tutti i 12 mesi coperti dagli estratti; l'anno in corso conta se
    ne mancano al massimo MESI_PREVISTI_MAX mesi, che si prendono dalla previsione stessa (`completamento`)."""
    anni = []
    for r in range(y - 1, y - 4, -1):
        if fine_mese(r, 12) < oggi:
            intero = all((r, mm) in presenti for mm in range(1, 13))
        else:
            intero = (r == oggi.year and 13 - oggi.month <= MESI_PREVISTI_MAX
                      and all((r, mm) in presenti for mm in range(1, oggi.month)))
        if intero:
            anni.append(r)
    return anni[:len(PESI_ANNI)]


def fattore_budget(y: int, budget: dict, ricavi: dict, rif: Optional[int] = None) -> Decimal:
    """Budget dell'anno ÷ ricavi dell'anno di riferimento (default l'anno prima). 1 se manca uno dei due (es. l'anno in
    corso, già senza budget)."""
    b, r = budget.get(y), ricavi.get(y - 1 if rif is None else rif)
    return b / r if b and r else UNO


def stima_altri_crediti(storico: dict, y: int, m: int) -> Decimal:
    """Altri crediti degli F24 con scadenza nel mese: stesso mese dell'anno prima o, se manca, di due anni prima."""
    for rif in (y - 1, y - 2):
        if (rif, m) in storico:
            return storico[(rif, m)]
    return ZERO


@dataclass
class Certa:
    data: date
    importo: Decimal
    gruppo: str                      # fisco, affitti, mutuo, ricorrenti, interventi, compensi, advertising, carte, stipendi, fornitori
    categoria: Optional[str] = None  # per sottrarla dalla stima (RAI da utenze, BCC da fornitori_sdd...)
    ident: Optional[int] = None      # id dell'impegno: serve alle prove
    codice: Optional[str] = None


GIORNO_STIPENDI = 10                # i netti di un mese si pagano il 10 del mese dopo
QUOTA_STIPENDI_PAGATI = Decimal("0.9")


def mese_dopo(y: int, m: int) -> tuple:
    return (y + 1, 1) if m == 12 else (y, m + 1)


def certe_stipendi(netti: dict, pagati: dict, oggi: date) -> list:
    """Uscite certe "Stipendi netti" dai cedolini: netto del mese M al 10 del mese dopo. Se il mese di pagamento è
    passato non si conta più; se è il mese in corso e gli stipendi già usciti in banca (`pagati`, categoria personale)
    arrivano al 90% del netto è pagato, altrimenti resta da pagare la differenza."""
    out = []
    corrente = (oggi.year, oggi.month)
    for (y, m), netto in sorted(netti.items()):
        pagamento = mese_dopo(y, m)
        if pagamento < corrente or not netto or netto <= 0:
            continue
        residuo = netto
        if pagamento == corrente:
            gia = pagati.get(corrente, ZERO)
            if gia >= netto * QUOTA_STIPENDI_PAGATI:
                continue
            residuo = netto - gia
        out.append(Certa(date(*pagamento, GIORNO_STIPENDI), residuo, "stipendi", "personale", None, f"stipendi:{y}:{m}"))
    return out


def cedolini_mancanti(netti: dict, oggi: date) -> Optional[tuple]:
    """(anno, mese) dei cedolini del mese scorso se dopo il 5 non sono ancora importati (e ne esistono di precedenti)."""
    precedente = (oggi.year - 1, 12) if oggi.month == 1 else (oggi.year, oggi.month - 1)
    if oggi.day > 5 and netti and precedente not in netti and max(netti) < precedente:
        return precedente
    return None


def applica_prova(certe: list, sposta: dict, togli: set, aggiungi: list) -> list:
    """Prova "cosa succede se": date spostate {id impegno: data}, codici tolti, voci aggiunte. Non cambia nulla."""
    out = []
    for c in certe:
        if c.codice in togli:
            continue
        out.append(Certa(sposta.get(c.ident, c.data), c.importo, c.gruppo, c.categoria, c.ident, c.codice))
    return out + list(aggiungi)


@dataclass
class DatiPrevisione:
    oggi: date
    orizzonte: date
    saldo_iniziale: Decimal
    entrate: dict                    # {(y, m): Decimal} storiche dalla banca
    uscite: dict                     # {codice categoria: {(y, m): Decimal positivo}} senza straordinari
    certe: list                      # [Certa]
    budget: dict = field(default_factory=dict)        # {anno: Decimal}
    ricavi: dict = field(default_factory=dict)        # {anno: Decimal}
    fidi: list = field(default_factory=list)          # [(importo, scadenza o None)]
    parametri: dict = field(default_factory=parametri_default)
    advertising: dict = field(default_factory=dict)   # {(y, m): Decimal} advertising addebitato dalle carte nel mese
    # {(y, m) di arrivo: (caparre in banca oggi, caparre per (y-1, m) in banca un anno fa o None se lo storico non basta)}
    caparre: dict = field(default_factory=dict)
    # {(anno in corso, mese): {gruppo: uscite}} dei mesi non ancora conclusi dell'anno in corso, dalla previsione
    # realista: completano l'anno come riferimento (vedi anni_riferimento_uscite). None = da calcolare.
    completamento: Optional[dict] = None
    # spese straordinarie tolte dallo storico delle uscite ({categoria: {(y, m): importo}}) e avvisi (mese con più
    # straordinarie che uscite): solo informativi, `uscite` è già al netto
    straordinarie_tolte: dict = field(default_factory=dict)
    avvisi_straordinarie: list = field(default_factory=list)


def _crescita(gruppo: str, fattore: Decimal, parametri: dict) -> Decimal:
    valore = parametri["crescita"].get(gruppo, 0)
    return fattore if valore is None else UNO + Decimal(str(valore)) / CENTO


def _mesi_con_dati(d: DatiPrevisione) -> set:
    """Mesi coperti dagli estratti conto. L'anno di riferimento è unico per tutte le categorie: una categoria senza
    spese in quel mese vale zero, non va a cercare lo stesso mese di un anno più vecchio."""
    return set(d.entrate).union(*(set(v) for v in d.uscite.values()))


def _storico_gruppi(d: DatiPrevisione, rif: int, m: int) -> dict:
    """Uscite per gruppo di stima nel mese `m` dell'anno `rif`: dalla banca o, per i mesi dell'anno in corso non ancora
    conclusi, dalla previsione (`completamento`)."""
    if d.completamento and (rif, m) in d.completamento:
        return d.completamento[(rif, m)]
    gruppi = {}
    for categoria, gruppo in GRUPPI_STIMA.items():
        valore = d.uscite.get(categoria, {}).get((rif, m), ZERO)
        if categoria == "carte":
            # L'advertising è deciso in Admin ed entra come impegno: qui restano solo le altre spese con carta
            valore = max(valore - d.advertising.get((rif, m), ZERO), ZERO)
        gruppi[gruppo] = gruppi.get(gruppo, ZERO) + valore
    return gruppi


def stime_mese(d: DatiPrevisione, y: int, m: int) -> dict:
    """{gruppo: stima} del mese, scenario realista, prima di togliere le uscite certe. Media pesata degli anni di
    `riferimento_uscite()`, ognuno portato all'anno `y` con il proprio fattore di crescita."""
    anni = riferimento_uscite(d, y, m)
    if not anni:
        return {}
    pesi = PESI_ANNI[:len(anni)]
    gruppi = {}
    for rif, peso in zip(anni, pesi):
        fattore = fattore_budget(y, d.budget, d.ricavi, rif)
        for gruppo, storico in _storico_gruppi(d, rif, m).items():
            crescita = _crescita(gruppo, fattore, d.parametri) if y > d.oggi.year else UNO
            gruppi[gruppo] = gruppi.get(gruppo, ZERO) + storico * crescita * peso
    totale_pesi = Decimal(sum(pesi))
    return {g: v / totale_pesi for g, v in gruppi.items()}


def riferimento_uscite(d: DatiPrevisione, y: int, m: int) -> list:
    """Anni usati da stime_mese() per il mese; senza un anno intero (primi mesi di dati) l'ultimo anno con quel mese
    concluso. L'anno in corso solo quando il completamento è pronto."""
    presenti = _mesi_con_dati(d)
    anni = [r for r in anni_riferimento_uscite(y, d.oggi, presenti) if r != d.oggi.year or d.completamento]
    if not anni:
        rif = anno_riferimento(y, m, d.oggi, presenti)
        anni = [rif] if rif is not None else []
    return anni


def completa_anno_corrente(d: DatiPrevisione) -> dict:
    """Uscite per gruppo dei mesi dell'anno in corso da oggi a dicembre, scenario realista: già avvenute nel mese +
    impegni certi della categoria + stima. Servono solo se l'anno in corso può fare da riferimento."""
    if 13 - d.oggi.month > MESI_PREVISTI_MAX:
        return {}
    d.completamento = {}                 # durante il calcolo l'anno in corso non fa da riferimento a sé stesso
    out = {}
    for r in calcola_scenario(d, "realista"):
        if r["anno"] != d.oggi.year:
            continue
        gruppi = dict(r["uscite_per_stima"])
        if "carte" in gruppi:            # gli estratti carta comprendono l'advertising, come lo storico della banca
            gruppi["carte"] = max(gruppi["carte"] - d.advertising.get((r["anno"], r["mese"]), ZERO), ZERO)
        out[(r["anno"], r["mese"])] = gruppi
    return out


def entrate_mese(d: DatiPrevisione, y: int, m: int) -> Decimal:
    rif = anno_riferimento(y, m, d.oggi, _mesi_con_dati(d))
    if rif is None:
        return ZERO
    return d.entrate.get((rif, m), ZERO) * fattore_budget(y, d.budget, d.ricavi, rif)


def rettifica_caparre(d: DatiPrevisione, y: int, m: int) -> Decimal:
    """Caparre per gli arrivi del mese già incassate in più (> 0) o in meno (< 0) dell'anno prima alla stessa data."""
    ora, rif = d.caparre.get((y, m), (ZERO, None))
    if rif is None:
        return ZERO
    return ora - rif * fattore_budget(y, d.budget, d.ricavi)


def _gia_avvenuto(storico: dict, y: int, m: int) -> Decimal:
    return storico.get((y, m), ZERO)


def calcola_scenario(d: DatiPrevisione, scenario: str) -> list:
    if d.completamento is None:
        d.completamento = completa_anno_corrente(d)
    p = d.parametri["scenari"][scenario]
    k_incassi = UNO + Decimal(str(p["incassi_pct"])) / CENTO
    k_stime = UNO + Decimal(str(p["uscite_stimate_pct"])) / CENTO
    mesi = mesi_tra(d.oggi, d.orizzonte)
    corrente = mesi[0]

    certe_mese = {}
    for c in d.certe:
        chiave = max((c.data.year, c.data.month), corrente)    # uno scaduto si paga nel mese in corso
        if chiave <= mesi[-1]:
            certe_mese.setdefault(chiave, []).append(c)

    righe, saldo = [], d.saldo_iniziale
    saldo_ordinario = d.saldo_iniziale      # stesso calcolo senza le spese straordinarie previste
    for y, m in mesi:
        certe = certe_mese.get((y, m), [])
        per_gruppo = {}
        tolte = {}
        for c in certe:
            per_gruppo[c.gruppo] = per_gruppo.get(c.gruppo, ZERO) + c.importo
            gruppo_stima = GRUPPI_STIMA.get(c.categoria) if c.categoria else None
            if gruppo_stima:
                tolte[gruppo_stima] = tolte.get(gruppo_stima, ZERO) + c.importo

        entrate = entrate_mese(d, y, m)
        stime = stime_mese(d, y, m)
        if (y, m) == corrente:
            entrate = max(entrate - _gia_avvenuto(d.entrate, y, m), ZERO)
            for categoria, gruppo in GRUPPI_STIMA.items():
                if gruppo in stime:
                    tolte[gruppo] = tolte.get(gruppo, ZERO) + _gia_avvenuto(d.uscite.get(categoria, {}), y, m)
        stimate = {g: max(v - tolte.get(g, ZERO), ZERO) * k_stime for g, v in stime.items()}
        # Uscite totali per gruppo di stima (certe della categoria + già avvenute + stimate): completano l'anno in corso
        per_stima = dict(stimate)
        for g, v in tolte.items():
            per_stima[g] = per_stima.get(g, ZERO) + v
        entrate *= k_incassi
        rettifica = rettifica_caparre(d, y, m)
        entrate = max(entrate - rettifica, ZERO)
        tot_certe = sum(per_gruppo.values(), ZERO)
        tot_stimate = sum(stimate.values(), ZERO)
        iniziale = saldo
        saldo = saldo + entrate - tot_certe - tot_stimate
        straordinarie = per_gruppo.get(GRUPPO_STRAORDINARIE, ZERO)
        saldo_ordinario = saldo_ordinario + entrate - (tot_certe - straordinarie) - tot_stimate
        righe.append({
            "anno": y, "mese": m, "saldo_iniziale": iniziale, "entrate": entrate, "rettifica_caparre": rettifica,
            "riferimento_entrate": anno_riferimento(y, m, d.oggi, _mesi_con_dati(d)),
            "riferimento_uscite": riferimento_uscite(d, y, m), "uscite_per_stima": per_stima,
            "riferimento_previsti": sorted({mm for (a, mm) in (d.completamento or {}) if a in riferimento_uscite(d, y, m)}),
            "uscite_certe": per_gruppo,
            "uscite_stimate": stimate, "totale_certe": tot_certe, "totale_stimate": tot_stimate, "saldo_finale": saldo,
            "straordinarie": straordinarie, "saldo_ordinario": saldo_ordinario,
        })

    for r in righe:
        fine = fine_mese(r["anno"], r["mese"])
        limite = fine + timedelta(days=GIORNI_CASSA_LIBERA)
        impegnato = sum((c.importo for c in d.certe if fine < c.data <= limite), ZERO)
        fido = sum((imp for imp, scad in d.fidi if scad is None or fine <= scad), ZERO)
        r["cassa_impegnata_90"] = impegnato
        r["cassa_libera"] = r["saldo_finale"] - impegnato
        r["fido"] = fido
        r["stato"] = "sotto_fido" if r["saldo_finale"] < -fido else "sotto_zero" if r["saldo_finale"] < 0 else "ok"
    return righe


def totali_per_anno(righe: list, tipo: str) -> list:
    """Righe mensili di uno scenario raggruppate per anno solare o alberghiero: saldo iniziale del primo mese,
    somme di entrate e uscite, saldo finale dell'ultimo. `completo` = tutti i 12 mesi dentro l'orizzonte."""
    out = []
    for r in righe:
        anno = anno_di(date(r["anno"], r["mese"], 1), tipo)
        if not out or out[-1]["anno"] != anno:
            out.append({"anno": anno, "etichetta": etichetta_anno(anno, tipo), "dal": (r["anno"], r["mese"]), "n_mesi": 0,
                        "saldo_iniziale": r["saldo_iniziale"], "entrate": ZERO, "totale_certe": ZERO, "totale_stimate": ZERO,
                        "straordinarie": ZERO})
        t = out[-1]
        t["n_mesi"] += 1
        t["al"] = (r["anno"], r["mese"])
        for k in ("entrate", "totale_certe", "totale_stimate", "straordinarie"):
            t[k] += r[k]
        t["saldo_finale"] = r["saldo_finale"]
    for t in out:
        t["completo"] = t["n_mesi"] == 12
    return out

