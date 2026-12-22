# HotelOS — Istruzioni per Claude Code

> **Prima di scrivere codice**: presentare strategia, file coinvolti, rischi. Attendere conferma.
> **Prima di lavorare su un modulo leggere il suo file in `docs/moduli/`** (indice in fondo): regole di dominio,
> bug già visti, decisioni. Qui solo le regole valide ovunque.
> **Documentazione**: a ogni modifica significativa (endpoint, modelli, logica) aggiornare `docs/moduli/<modulo>.md`
> scrivendo la **regola valida oggi** nella sezione giusta, in poche righe; la storia (prove, numeri, versioni
> intermedie) solo se serve a capire il perché. Questo file resta corto: niente storie di bug qui.
> **Dopo ogni modifica testata**: commit dei file coinvolti e `git push origin main`.
> **Progetto v5 in corso** (riscrittura organica, coesistenza sullo stesso DB): a inizio sessione leggere
> `docs/v5-roadmap.md` ("Stato attuale"), a fine sessione spuntare le voci fatte e aggiungere una riga al registro.
> Questo progetto è **in manutenzione**: solo correzioni urgenti, nessuna nuova funzione (vanno in v5).
> **Versionamento** (`frontend/src/version.js`, APP_VERSION + APP_VERSION_DATE a ogni commit): PATCH = fix/tweak,
> MINOR = nuova funzionalità/sezione, MAJOR = nuovo modulo o redesign.

## Progetto e stack
Gestione alberghiera del gruppo (CLB=Club Hotel 45cam, DPH=Du Parc 43cam, INT=International 45cam), lingua italiano.
Stack: FastAPI + SQLAlchemy + Alembic + PostgreSQL / React + Vite / openpyxl + reportlab / pytest.
Ristoranti MMS (Maremosso, a Du Parc, stessa P.IVA) e BON (Buona Onda, a International): nessun dato Welcome, incassi
a mano in Corrispettivi. KMDIMARE = aggregatore virtuale del gruppo (Dipendenti).
Stagioni: tabella `hotel_seasons` (2026: DPH 01/05–19/09, CLB e INT 30/05–19/09); date fuori stagione nei parser =
WARNING (`righe_fuori_stagione`), non errore.

## Struttura
`backend/app/`: `services/` (logica), `routers/`, `models/` (registrare ogni nuovo file in `models/__init__.py`),
`schemas/`, `permessi.py`, `utils/locale_it.py`; `backend/alembic/versions/` (ordine per `down_revision`).
`frontend/src/`: `pages/` (`admin/` sotto-pagine Admin), `components/` (`ui/` libreria), `utils/format.js`.
`docs/moduli/` documentazione, `scripts/` script operativi, `uploads/` file caricati (non committare; collegamento a
`HOTELOS_UPLOADS_DIR`, nel DB percorsi relativi via `app/utils/archivio.py`, `deploy-sviluppo.md`).

## Revenue CSV (dettagli in `revenue.md`)
File in coppia: file1 = RICAVI TRAT con ristorante, file2 = solo alloggio. `revenue_rooms = file2.RICAVI_TRAT`,
`revenue_fnb = file1 − file2` (mai negativo), `revenue_extra = EXTRA_TRATT`, `revenue_total = rooms + fnb + extra`.
Scartare righe con "(SDLY)"/"(LY)" o senza data dd/mm/yyyy. Virgola decimale. `parse_coppia()` riconosce il file
comprensivo (somma maggiore) e rifiuta due file identici.

## KPI — regole invarianti
**MAI medie semplici: sempre totali aggregati** (anche per il gruppo: ADR = Σrooms_revenue / Σrooms_sold).
occupancy = rooms_sold / rooms_available (%) · adr = revenue_rooms / rooms_sold · revpar = revenue_rooms /
rooms_available · trevpar = revenue_total / rooms_available · rmc = revenue_total / rooms_sold ·
inc_fnb/inc_rooms = revenue_fnb/rooms ÷ revenue_total. Divisione per zero → None. `KPISchema` include `revenue_total: Optional[float]`.
Settimana commerciale Sabato→Venerdì, KPI settimanali sui totali. ⚠️ L'ADR ufficiale non è il prezzo camera (`revenue.md`).

## Funzioni centrali — non duplicare
- `aggrega_totali_righe(righe)` (`kpi_calculator.py`): unica somma di RigaRevenue.
- `_carica_righe(db, hotel_code, snapshot_date, da, a)` (`dashboard.py`): unica lettura di daily_revenue (senza
  snapshot: la più recente per hotel e giorno, mai la somma); `_raggruppa_per_hotel(righe)`.
- `kpi_stagione` è il campo canonico di DashboardHotelResponse. Confronto settimanale in DashboardGruppo.jsx per `week_start`.
- Tra moduli si leggono i dati **chiamando le funzioni esistenti** (molti endpoint sono funzioni Python chiamabili
  passando `db`), mai riscrivendo la query: vedi "Collegamenti" nei file dei moduli.

## Database — vincoli chiave
- `daily_revenue`: `snapshot_date` NOT NULL, UNIQUE (hotel_code, data, snapshot_date); `hotel_id` FK nullable, filtrare su `hotel_code`.
- `imports`: UNIQUE (hotel_code, snapshot_date). `budget_entries`: UNIQUE (hotel_id, season_year, week_start, version).

## Configurazione (`app_config`)
`week_start_weekday`='5', `anno_confronto_giorni_offset`='364', `anno_confronto_tolleranza_giorni`='30',
`cors_origins` (letto solo all'avvio), `app_name`, `cc_colori_reparti`; altre chiavi descritte nei moduli.
`weekly_aggregator._leggi_week_start()` ha cache (`_reset_week_start_cache()` nei test).
Endpoint `GET/PUT /config/`, `GET /config/{key}`, `GET|PUT /config/cc-colori/mappa`.

## Autenticazione
Ruoli `admin` / `viewer`. JWT HS256 (PyJWT), 8h, token in `localStorage('auth_token')`. `SECRET_KEY` obbligatoria in
`backend/.env` (≥ 32 caratteri, non quella di esempio). L'app è pubblica: l'utente `admin` di installazione è
**disattivato** (mai riattivarlo senza cambiare la password; gli admin sono nominativi).
- Lettura `richiedi_utente_attivo`; scrittura (upload, budget, admin/*) `richiedi_admin`; login senza auth (5/15min per IP).
- Permessi per modulo: `richiedi_permesso(code, 'vedere'|'modificare'|'importare')` (`app/permessi.py`, oggi Cash Flow).
- Agenti AI: header `X-API-Key`, sola lettura salvo le scritture concesse alla singola chiave (`SCRITTURE_AGENTI`, oggi utenze di Produzione), mai valida su `richiedi_admin` (sì su `richiedi_admin_o_agente`, letture Attività; `admin-moduli.md`).
- `api/client.js` allega il Bearer, 401 → `/login?sessione_scaduta=1`.

## Moduli (dettagli in `admin-moduli.md`)
`revenue` (/dashboard/gruppo), `produzione` (/statistiche-produzione), `budget`, `usali`, `dipendenti`,
`corrispettivi`, `forecast`, `tesoreria` (nome visibile "Cash Flow"). Home (`/home`) e Attività (`/attivita`) non sono moduli.
**Nuovo modulo**: riga in `modules` + `module_permissions` → pagina JSX → `lazyConRicarica()` e `<Route moduleCode="">`
in App.jsx → **prefisso in `rilevaModuloAttivo()` e caso in `getSubnav()` di `NavBar.jsx`** (a mano).
Admin: `/admin` → `AdminUnificato.jsx`, sezioni `?s=`; un nuovo gruppo in `SEZIONI` eredita sidebar e persistenza.

## Sviluppo, test e deploy (dettagli in `deploy-sviluppo.md`)
Server Linux `kmdimare-server`, cartella `/srv/progetti/hotel-os`.
```bash
cd backend && source venv/bin/activate && uvicorn app.main:app --reload --port 8000   # sviluppo
cd frontend && npm run dev
cd backend && source venv/bin/activate && pytest tests/ -v
cd backend && source venv/bin/activate && ruff check app tests   # 0 avvisi
cd backend && source venv/bin/activate && alembic check          # dopo ogni migrazione: "No new upgrade operations detected"
cd frontend && npm run lint                                      # 0 errori (identificatori non definiti che vite build non vede)
cd frontend && npm run build                                     # dopo modifiche frontend (produzione serve dist/)
```
- Produzione: nginx serve `frontend/dist/` + proxy verso uvicorn (systemd `hotelos-backend`, utente `hotelos`).
  Endpoint/modelli nuovi → riavvio backend: `hotelos-restart` (`--build` anche frontend). Claude usa
  `sudo -n systemctl restart hotelos-backend` **solo su richiesta esplicita**. Mai uvicorn a mano sulla porta 8000.
- URL API: mai hardcoded, importare `API_URL` da `api/client.js` (`VITE_API_URL` in `.env`).
- **Test**: DB `hotel_os_test` (`TEST_DATABASE_URL`, letto solo da `tests/_db.py`; mai URL o `SessionLocal` nei test).
  Schema da `create_all()`: ogni indice/vincolo di una migrazione va dichiarato anche nel modello. La fixture `client`
  sovrascrive anche `richiedi_admin`/`richiedi_utente_attivo` (`lambda: SimpleNamespace(id=None)`).
  **Mai dati reali nei test che cancellano** (valori sintetici).
- Cartelle `uploads/` scritte dal backend (utente `hotelos`) richiedono ACL (vedi USALI e Cash Flow).

## Localizzazione
`MESI_IT`, `GIORNI_IT`, `formatta_data_it()`, `formatta_euro_it()` solo in `utils/locale_it.py`, mai ridefiniti.
UI: date in italiano, euro con €, percentuali con %, occupancy sempre in %.

## Utility frontend (`utils/format.js`)
- `formatEuro`, `formatEuroK`, `formatEuroIntero`, `formatPerc`, `formatN`, `formatData`, `addDays`, `isoLocale`,
  `oggiIso`, `calcolaDelta`, `copiaTesto` (mai `navigator.clipboard` diretto: in HTTP da LAN è undefined).
- `percentualiA100(valori, decimali=1)` per ogni legenda/colonna "% sul totale" (somma sempre 100).
- **Errori**: `mostraErrore(e)` obbligatorio in ogni catch (mai `e.response?.data?.detail || e.message`);
  `erroreDaSegnalare(e)` (null sul 404) per i caricamenti principali → `if (m) avvisi.errore(m)`;
  `await leggiErroreBlob(e)` prima, nei download `responseType: 'blob'`. Catch silenziosi ammessi solo con un commento
  sul perché (liste di supporto, confronti opzionali, endpoint solo admin, preferenze da localStorage, Login/Stampante RT).
- **Date**: mai `toISOString()` su un `Date` locale (mezzanotte italiana = giorno prima in UTC): `isoLocale(d)`/`oggiIso()`.
  Campo data che salva subito: salvare all'uscita/Invio, mai a ogni `onChange` (`InputDataSalvata` in `AdminTesoreria.jsx`).
- Mai leggere stato React dentro un `setTimeout` di debounce (ref o valore passato). `key` sul `<Fragment>` del `.map()`.

## Libreria UI (catalogo in `libreria-ui.md` e Admin → Sistema → Libreria UI `?s=ui-kit`)
Tutte le pagine usano `components/ui/` (`Button`, `PageHeader`, `Card`, `Tabs`, `SegmentedControl`, `ToggleIva`,
`NavMese`, `NavAnno`, `Table`/`Th`/`Td`, `Badge`, `HotelTag`, `Messaggio`, `Modal`, `Drawer`, `KpiTile`, `DropZone`,
`ThOrdinabile`, `Paginazione`…) + `ExportMenu`, `TooltipConTotale`, `NavigazioneSnapshot`, `pastReferenceArea()`.
Aggiornare il catalogo quando si aggiunge un componente. Prima di costruire un elemento, riusare il pattern esistente.
- Colori/testi solo da `styles/tokens.js` e `styles/ui.css` (allineati); niente esadecimali a mano; `fontSize` solo
  11/12/13/14/16/18/22. Colore principale `#1e3a5f`; colore del modulo solo in NavBar; arancione solo `ToggleIva`;
  viola `colors.accent` solo per "valore manuale che sostituisce il dato automatico".
- Strutture `coloreStruttura()` (DPH verde, CLB blu, INT ambra); serie `coloreSerie(idx)`; confronto = stesso colore +
  `STILE_CONFRONTO`; serie che si sommano → `<Tooltip content={<TooltipConTotale />} />`.
- `useConferma()` al posto di `confirm()`, `useAvvisi()` al posto di `alert()`.
- Mai `<table>` nuda: `<Table>`, righe speciali con classi `ui-riga-*`.
- `pastReferenceArea(data, 'week_start', 'label')` su ogni grafico temporale, come **funzione inline**.

## Principi di progettazione
- **Riuso**: lookup condivisi in `models/shared.py` + `routers/lookup.py`; costanti di più moduli in `app/utils/`;
  componenti in `components/`; verificare se esiste già una tabella simile. Router grandi divisi per dominio sotto
  lo stesso prefix (aggregatore + `*_shared.py`, costanti importate da lì).
- **Selettore mese/anno**: default **mese precedente** (`meseAnnoPrecedente()` in `produzioneHelpers.js`; a gennaio →
  dicembre dell'anno prima). Non per le viste "anno intero" (default anno corrente) né Attività ricorrenti (mese in corso).
- **Colori configurabili** fin dall'inizio per categorie/serie: colonna `colore VARCHAR(7)` + swatch e campo hex in
  Admin; priorità colore DB → costante per categoria → palette ciclica.
- **Import**: idempotente (`on_conflict=salta|aggiorna`), righe `modificato_manualmente` mai sovrascritte, anteprima +
  conferma per i file importanti, eliminazione con `?conferma=true`; ogni import ricorrente va anche nello
  scadenziario delle Attività (`CATALOGO` + `_evidenze()`).

---

## Indice dei moduli (`docs/moduli/`)
Cash Flow, Corrispettivi, Forecast, USALI e Produzione hanno anche `<modulo>-diario.md` (storia integrale: bug, prove,
scelte scartate): aprirlo solo se serve il perché di una regola.
| File | Contenuto | Da sapere subito |
|---|---|---|
| `revenue.md` | Revenue CSV, Dashboard Hotel e Gruppo, Export | ADR PMS ≠ prezzo camera; Mr Preno mette spiaggia/parcheggio sulla prima notte; riga TOTALE sui totali |
| `admin-moduli.md` | Moduli, permessi, NavBar, Admin, chiavi API agenti, Camere, lookup | `rilevaModuloAttivo()`/`getSubnav()` a mano; `corr-tipi-doc` sola consultazione |
| `deploy-sviluppo.md` | Deploy, nginx, cache, upload grandi, test, npm | `npm run build` dopo modifiche frontend; DB di test |
| `libreria-ui.md` | Componenti UI, token, principi grafici | sfondo righe speciali su ogni `<td>` (o `ui-riga-*`) |
| `home-attivita.md` | Home/Cruscotto, tachimetri, Attività ricorrenti | costo del lavoro solo nell'endpoint admin; nuovi import → `CATALOGO` |
| `dipendenti.md` | Cedolini PDF, centri di costo, report | cancellare più import dello stesso dipendente svuota `employee_cc_default`; CF sintetici nei test |
| `corrispettivi.md` | Registro fiscale, RT, Cassa, Analisi Ricavi, Stampante RT | imponibile = lordo/(1+aliquota); caparre escluse; categorie mai ricalcolate dopo l'import |
| `forecast.md` | OTB, Maturato, Pace, Cancellazioni Welcome | `prenotazioni_cancellate` contiene anche le non disdette; filtri per anno di arrivo |
| `budget.md` | Budget hotel e ristoranti, proiezione/pickup | camere vendute per eccesso (mai `round()`) |
| `produzione.md` | Statistiche Produzione, pasti, ricavi camere, occupazione | dedup su `oid_welcome`; cambio mapping → "Ricalcola categorie" |
| `usali.md` | Conto Economico, CE contabile, F&B, Movimenti Attivi | MMS accorpato su DPH; importi `Numeric(14,4)`; costo lavoro dai cedolini |
| `backup.md` | Backup notturno (systemd, Raspberry, GitHub) | backup come `gino`, backend come `hotelos` (ACL) |
| `tesoreria.md` | Cash Flow: regole attuali, stato fasi (storia in `tesoreria-diario.md`) | Fase 4 C/D in attesa di dati: controllare i criteri a ogni sessione; ok esplicito prima del codice |
| `wave.md` | Indice WAVE a fasi | dati Revenue ÷ 1,10; riferimento = migliore degli anni precedenti |
