# HotelOS v5 — Roadmap

> **Come si usa questo file**: è il punto di riferimento comune tra le postazioni. A inizio sessione `git pull` e
> leggere "Stato attuale"; a fine sessione spuntare le voci fatte (`[x]`), aggiornare "Stato attuale", aggiungere una
> riga al "Registro sessioni", poi commit e `git push origin main`.
> Il file vive in `hotel-os/docs/` finché non esiste il repository v5 (punto 2.1); poi si sposta lì e qui resta un rimando.

## Stato attuale
- **Fase in corso**: 2 — Fondamenta v5 (codice fatto e provato in locale; mancano i passi dell'utente: GitHub, installazione, Cloudflare)
- **Prossimo passo**: utente → repository GitHub `hotel-os-5` + deploy key, `sudo bash deploy/installa.sh`, hostname Cloudflare `hotelos5`/`hotelos5-api`; poi prova online e link tra le due versioni (2.13)
- **Moduli sul nuovo**: nessuno
- **Aggiornato**: 22/12/2026

## Principi (decisi il 22/12/2026)
- Struttura nuova, **logica trasferita e verificata dai test esistenti**, non reinventata.
- Stesso database `hotel_os`, i due progetti coesistono; le migrazioni restano del vecchio finché non si spegne
  (modifiche allo schema solo additive).
- **Un modulo, un proprietario**: quando un modulo passa al nuovo, nel vecchio diventa sola lettura con rimando.
- Sul vecchio durante il porting: solo correzioni urgenti, nessuna nuova funzione (Cash Flow Fase 4 rimandata).
- Coerenza dei numeri verificata da Claude con confronti automatici vecchio/nuovo sui dati reali (Fase 5);
  all'utente le decisioni sulle differenze e la prova d'uso.
- Stack: FastAPI + SQLAlchemy 2 + PostgreSQL + Pydantic su tutti gli endpoint / React + TypeScript + Vite +
  TanStack Query/Table + Tailwind + shadcn/ui + Recharts, PWA. uv per le dipendenze Python.

## Stima
Circa 19–21 giorni di sessione. Obiettivo dei primi 10 giorni (entro il 03/01/2027): Fasi 0–5 e i moduli
Revenue/Dashboard, Home, Produzione, Budget, Forecast.

---

## Fase 0 — Decisioni
- [x] Approccio: struttura nuova + logica trasferita con i test (confermato 22/12/2026)
- [x] Ordine dei moduli (confermato 22/12/2026: Revenue → Home/Produzione → Budget/Forecast → Corrispettivi → Dipendenti → USALI → Cash Flow → Admin/Attività)
- [x] Indirizzo finale: **`hotelos.kmdimare-hub.com`** (sito) e `hotelos-api.kmdimare-hub.com` (API), passano al nuovo allo spegnimento (deciso 22/12/2026)
- [x] Indirizzi provvisori durante la coesistenza: `hotelos5.kmdimare-hub.com` e `hotelos5-api.kmdimare-hub.com` (confermati 22/12/2026)
- [x] Login separato nei due siti con le stesse credenziali, niente cookie condiviso (confermato 22/12/2026)
- [ ] Stile grafico: approvazione del prototipo (Fase 3)

## Fase 1 — Preparazione sul vecchio progetto
- [x] Cartella neutra per i file caricati (`/srv/progetti/hotelos-dati/uploads`, fuori da entrambi i progetti, senza sudo) con ACL per `hotelos`
- [x] Migrazione `upl001_2026`: 214 percorsi assoluti → relativi (`tesoreria_*`, `usali_import`), `app/utils/archivio.py`, `HOTELOS_UPLOADS_DIR`
- [x] Spostamento dei 426 MB di `uploads/` (400 file), collegamento simbolico al vecchio posto, 214/214 file del DB ritrovati
- [ ] Prova dall'interfaccia: fatture estere ok (22/12); restano un estratto conto e un file USALI (**utente**)
- [x] Backup notturno: aggiunto rsync dei file caricati sul Raspberry (prima non erano salvati), prima copia fatta a mano (382 file, 426 MB)
- [ ] Verifica del backup notturno del 23/12/2026 (`uploads_ok: true` nel log)
- [x] Token di sola lettura per i confronti: spostato alla Fase 5, si crea quando serve
- [x] Vecchio progetto in "manutenzione": nota in `CLAUDE.md`

## Fase 2 — Fondamenta v5
- [x] 2.1 Cartella `/srv/progetti/hotel-os-5`, git locale, chiave `~/.ssh/hotelos5_deploy_key` (host `github-hotelos5`), `CLAUDE.md`, `docs/architettura.md`, `docs/moduli/` copiata
- [ ] 2.1b Repository GitHub privato `ginoscola/hotel-os-5` con la deploy key in scrittura (**utente**), primo push, roadmap spostata lì
- [x] 2.2 Backend: struttura `app/modules/<modulo>/{models,schemas,service,router}.py`, configurazione, connessione al DB condiviso (nessuna migrazione)
- [x] 2.3 Modelli SQLAlchemy 2 tipizzati (utenti, permessi, moduli, hotel, stagioni, config) + `test_schema.py` sullo schema reale: passa
- [x] 2.4 Stessa tabella utenti e password (bcrypt compatibile), **chiave di firma diversa** + `aud=hotelos5`, scope `modulo:vedere|modificare|importare` + `admin` dalle tabelle del vecchio
- [x] 2.5 Convenzioni comuni: errori, paginazione, filtri, `?conferma=true`, `on_conflict`
- [x] 2.6 Strumenti: uv, ruff, pytest su un DB di test **separato `hotel_os5_test`** (i test dei due progetti in parallelo sullo stesso DB si rovinerebbero a vicenda), generazione del client TypeScript da OpenAPI
- [x] 2.7 Frontend (React 19, TypeScript 5.9 — il 7 non è ancora supportato dagli strumenti, React Router 7, TanStack Table 8): Vite + TypeScript + Tailwind + shadcn/ui + TanStack Query/Table, tema dai token attuali (colori strutture, `#1e3a5f`)
- [x] 2.8 Layout responsive: sidebar su desktop, barra in basso su telefono, vista tablet; Ctrl+K; tema scuro
- [x] 2.9 PWA installabile (manifest, icone, service worker); sui telefoni si installa definitivamente dopo il passaggio a `hotelos.kmdimare-hub.com`
- [x] 2.10 Componenti base: tabella (schede su telefono), grafico standard (tooltip con totale, area passata, confronto), KPI tile, selettori mese/anno, modali, avvisi
- [ ] 2.11 Server: servizio `hotelos5-backend` su **:8030**, nginx **:8090** (sito) e **:8091** (API) — 8010/8082/8083 erano di KlanSwim; file pronti in `deploy/`, `hotelos5-restart` fatto; installazione `sudo bash deploy/installa.sh` (**utente**)
- [ ] 2.12 Cloudflare: `hotelos5.kmdimare-hub.com` → `http://localhost:8090`, `hotelos5-api.kmdimare-hub.com` → `http://localhost:8091` (**utente**)
- [ ] 2.13 Link di passaggio tra vecchia e nuova versione nelle due NavBar

## Fase 3 — Prototipo grafico
- [ ] Dashboard Gruppo su desktop, tablet e telefono (dati reali)
- [ ] Una pagina tabellare (es. scadenzario) su desktop e telefono
- [ ] Screenshot Playwright e approvazione dell'utente

## Fase 4 — Token e agenti IA
- [ ] Tabella token (hash, nome, scope, scadenza, limite richieste, ultimo uso), migrazione additiva dalle `api_keys` attuali
- [ ] Gestione token in Admin: crea (mostrato una volta), revoca, registro chiamate
- [ ] Registro operazioni (audit log) per utenti e agenti su ogni scrittura
- [ ] Scritture delicate "in attesa di conferma" di un admin
- [ ] Server MCP con i primi strumenti (KPI, scadenzario, incassi) che rispettano gli scope
- [ ] Prova da VS Code / Claude con un token dedicato

## Fase 5 — Sistema di confronto vecchio/nuovo
- [ ] Token di sola lettura dedicato ai confronti (chiave API del vecchio)
- [ ] Mappa endpoint vecchio ↔ nuovo (`parita/mappa.yaml`)
- [ ] Confronto letture: combinazioni hotel × periodo × snapshot × filtri, tolleranza 0,01, report delle differenze
- [ ] Confronto import su due copie usa e getta del DB con gli stessi file reali (copie solo sul server, poi cancellate)
- [ ] Confronto export Excel/PDF sui valori estratti
- [ ] Confronto pagine con Playwright (numeri mostrati + screenshot desktop/tablet/telefono)
- [ ] Esecuzione notturna durante la coesistenza con email in caso di differenze

---

## Moduli
Per ogni modulo gli stessi passi:
1. servizi trasferiti + test del vecchio che passano
2. endpoint con schemi Pydantic
3. pagine (desktop + telefono)
4. confronto vecchio/nuovo senza differenze non spiegate
5. differenze decise dall'utente e annotate in `docs/moduli/<modulo>.md`
6. strumenti MCP del modulo
7. vecchio in sola lettura con rimando al nuovo

| # | Modulo | Stima (gg) | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|---|
| M1 | Revenue + Dashboard Hotel/Gruppo + Export | 1,5 | | | | | | | |
| M2 | Home / Cruscotto | 0,5 | | | | | | | |
| M3 | Produzione | 1 | | | | | | | |
| M4 | Budget | 1 | | | | | | | |
| M5 | Forecast | 1 | | | | | | | |
| M6 | Corrispettivi (+ Analisi Ricavi, Stampante RT) | 1,5 | | | | | | | |
| M7 | Dipendenti | 1,5 | | | | | | | |
| M8 | USALI | 1,5 | | | | | | | |
| M9 | Cash Flow | 3–4 | | | | | | | |
| M10 | Admin + Attività | 1,5 | | | | | | | |
| M11 | Indice WAVE | 0,5 | | | | | | | |

Legenda celle: vuota = da fare, `…` = in corso, `✓` = fatto.

---

## Fase 6 — Spegnimento del vecchio
- [ ] Tutti i moduli con il passo 7 fatto
- [ ] 1–2 settimane di vecchio in sola lettura senza differenze nel confronto notturno
- [ ] Chiavi API degli agenti migrate ai token, oppure alias dei vecchi indirizzi attivi
- [ ] Migrazioni Alembic passate al nuovo (migrazione di base dello schema attuale)
- [ ] Cloudflare/nginx: `hotelos.kmdimare-hub.com` e `hotelos-api.kmdimare-hub.com` puntano al nuovo (porte :8082/:8083); vecchie pagine reindirizzate alle nuove corrispondenti
- [ ] Indirizzi provvisori `hotelos5*` reindirizzati a `hotelos.kmdimare-hub.com`, poi rimossi
- [ ] Configurazione del server MCP e degli agenti aggiornata all'indirizzo definitivo
- [ ] `hotelos-backend` fermato e disattivato (non cancellato)
- [ ] Primo backup notturno verificato a mano
- [ ] Dopo un mese: archiviazione della cartella del vecchio, rimozione degli alias non più chiamati
- [ ] Documentazione e memoria aggiornate ai nuovi percorsi

---

## Registro sessioni
| Data | Postazione | Fatto |
|---|---|---|
| 22/12/2026 | server (VS Code) | Analisi del progetto attuale, report, decisione di procedere, roadmap creata; indirizzo finale = hotelos.kmdimare-hub.com |
| 22/12/2026 | server (VS Code) | Fase 1: uploads in `/srv/progetti/hotelos-dati`, percorsi relativi (v4.62.1), backup dei file sul Raspberry |
| 22/12/2026 | server (VS Code) | Fase 2: fondamenta v5 in `/srv/progetti/hotel-os-5` (5.0.0-alpha.1): 13 test backend + 12 frontend, schermate desktop/tablet/telefono ok; DB `hotel_os5_test` creato dall'utente |
