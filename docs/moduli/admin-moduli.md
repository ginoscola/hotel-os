<!-- Spostato da CLAUDE.md il 07/11/2026, testo invariato: dove si legge "questa sezione" o "in CLAUDE.md" si intende questo file. Le regole generali restano in CLAUDE.md. -->

## Architettura modulare
Moduli: `revenue` (/dashboard/gruppo), `produzione` (/statistiche-produzione — Statistiche Produzione, vedi sezione dedicata), `budget` (/budget), `usali` (/usali — Conto Economico, Movimenti Attivi, CE contabile, Food & Beverage, vedi sezioni dedicate), `dipendenti` (/dipendenti), `corrispettivi` (/corrispettivi), `forecast` (/forecast), `tesoreria` (/tesoreria — flusso di cassa, vedi sezione Modulo Cash Flow; endpoint con permessi per modulo di `app/permessi.py`).
Tabelle: `modules` (code PK, name, icon, route, ordine, attivo, colore), `module_permissions` (module_code, ruolo, puo_vedere, puo_modificare, puo_importare).
NavBar L1: tab moduli da `GET /modules/`; L2: sotto-nav del modulo attivo.
Su schermi ≤ 768 px (cellulare, v4.32.0) L1 mostra solo logo e pulsante ☰, che apre un menu a tendina con moduli, Admin e
utente/Esci (si chiude al cambio pagina); L2 scorre in orizzontale. Regole solo in `@media` di `NavBar.css`: il computer non cambia.
Stile (v4.34.0, "F6"): L1 a tasti a tutta altezza (64 px) separati dal fondo scuro `--color-nav-fondo`, **senza icone**;
ogni tasto ha in basso una striscia del colore del modulo (`modules.colore`, passato come variabile CSS `--c`), l'attivo è
bianco con riga in alto del colore e si unisce alla L2 chiara (46 px, voce attiva sottolineata). Logo grande con nome e
versione sotto; Admin = ingranaggio SVG in un tasto quadrato (giallo solo dentro `/admin`, v4.35.1); blocco utente con nome e ruolo. Sotto 1360 px i tasti si stringono, sotto 1100 px spariscono nome app e
utente. I nomi dei moduli in `modules.name` sono con la sola iniziale maiuscola (es. "Statistiche occupazione"):
il menu li mostra così come sono, quindi un nuovo modulo va scritto allo stesso modo.
Permessi: al login → `localStorage['moduli_permessi']`; ProtectedRoute verifica `puo_vedere`.
**Permessi lato backend per modulo** (`app/permessi.py`, ottobre 2026): `permessi_modulo(db, utente,
modulo)` è l'unica implementazione delle regole (admin sempre tutto; modulo disattivato = niente per
i non admin; ruolo da `module_permissions`; override per utente solo su `puo_vedere`), usata sia da
`lista_moduli()` (NavBar) sia dalla dipendenza `richiedi_permesso(code, 'vedere'|'modificare'|
'importare')` → 403. Modificare/importare richiedono anche vedere. Oggi la usa solo Cash Flow; gli
altri moduli restano su `richiedi_admin`/`richiedi_utente_attivo`.
**Aggiungere modulo**: riga in `modules` → righe `module_permissions` → pagina JSX → `<Route moduleCode="">` in App.jsx. Appare automaticamente in NavBar (tab L1 + link).
⚠️ **Ma il tab NON risulta evidenziato come attivo se la sua route non è aggiunta anche in
`rilevaModuloAttivo()`** (`NavBar.jsx`): quella funzione decide quale tab colorare come "attivo"
con una whitelist manuale di prefissi (`pathname.startsWith('/budget')` ecc.), separata dal routing
vero e proprio di React Router — non basata su `m.route` dei moduli caricati da `GET /modules/`.
Bug reale (trovato settembre 2026): mancavano sia `produzione` (`/statistiche-produzione`, aggiunto
da `prod004_2026` come modulo separato da USALI) sia `forecast` (`/forecast`), quindi su quelle pagine
restava evidenziato "Statistiche" (default di fallback della funzione). Corretto aggiungendo entrambi
i prefissi mancanti — ma resta un passo manuale da ricordare a ogni nuovo modulo, non automatico.
⚠️ **`getSubnav()` (`NavBar.jsx`) mostrava "— in sviluppo" sotto la NavBar per ogni modulo diverso
da `revenue`** (unico con una vera sotto-nav propria, i link agli hotel): un fallback rimasto da
quando gli altri moduli erano effettivamente non ancora fatti, mai aggiornato mano a mano che sono
stati completati — visibile ancora a settembre 2026 su Forecast, Dipendenti, Corrispettivi e
Statistiche Produzione, tutti e quattro pienamente funzionanti (hanno le proprie tab interne, che
già fanno da sotto-navigazione). Corretto facendoli rientrare in un caso a parte che ritorna `[]`
(nessuna sotto-nav, il banner non compare perché il rendering è condizionato a `subnav.length > 0`)
invece di cadere nel fallback "non ancora implementato". **Budget e Usali non toccati** (non
richiesto): mostrano ancora "in sviluppo" finché non verrà chiesto esplicitamente anche per loro.

## Area Admin (`/admin` → AdminUnificato.jsx, sidebar `?s=`)
**Comune**: `utenti` (CRUD), `agenti-ai` (chiavi API degli agenti AI, vedi sotto), `stagioni` (stagioni operative), `hotel-camere` (nome e camere di default degli hotel, anagrafica
camere con disattivazione al posto dell'eliminazione — `AdminHotelCamere.jsx`, v4.31.0; test `test_rooms_hotels.py`), `moduli` (attiva/disattiva/permessi), `attivita` (frequenze dello scadenziario, vedi "Attività ricorrenti")
**Revenue**: `revenue-import` (bulk import), `revenue-test` (cancella is_test)
**Dipendenti**: `dip-cc` (AdminCentriDiCosto), `dip-colori` (colori CC), `dip-test`
**Corrispettivi**: `corr-tipi-doc`, `corr-pagamenti`, `corr-classificazione` (CorrClassificazioneTrattamenti)
⚠️ **`corr-tipi-doc` e `corr-pagamenti` sono stati vuoti fino a settembre 2026** (bug reale, corretto
in v3.15.8): chiamavano `/corrispettivi/config/tipi-documento|tipi-pagamento`, indirizzi mai esistiti
nel backend (404, verificato anche nello storico git). Correzione scelta per non toccare dati né totali:
- `corr-pagamenti` ora usa la tabella vera `tipi_pagamento` via `/lookup/tipi-pagamento` (GET con
  `solo_attivi=false`, POST `codice/descrizione/categoria/ordine`, PUT `attivo`). Quella tabella alimenta
  **solo** la tendina "Forma di pagamento" di *Modifica documento* in Scontrini/Fatture: i report (Forme di
  pagamento, Cassa, % contante in Home) usano la mappa fissa `METODO_A_CATEGORIA_INCASSO` in
  `corrispettivi_report.py`, quindi modificarla non cambia nessun totale. Nessun endpoint di cancellazione:
  solo attiva/disattiva. (In tabella ci sono sia "XPAY-Nexi" sia "xpay", probabile doppione: lasciato
  all'utente da disattivare dal pannello.)
- `corr-tipi-doc` è ora una **scheda di sola consultazione** (`REGOLE_TIPO_DOCUMENTO` in
  `AdminUnificato.jsx`): non esiste nessuna tabella, la classificazione SC/SCA → scontrino, F → fattura,
  CP/FD/altri → escluso è una regola fissa dell'import (`TIPI_SCONTRINO`/`TIPI_FATTURA` in
  `corrispettivi_excel_parser.py`) legata alle regole fiscali. Renderla configurabile rischierebbe di
  cambiare cosa entra nei totali trasmessi ad AdE — scelta esplicita di non farlo. Se cambia la regola
  nel parser, aggiornare anche la scheda.
Eliminata anche la vecchia `pages/Admin.jsx` (pre-v2.0, non più collegata a nessuna rotta): tutte le
sue sezioni esistono in `AdminUnificato.jsx`, tranne "prefissi struttura", che chiamava un indirizzo
inesistente e non aveva mai funzionato.
**USALI**: `usali-kpi` (range KPI), `usali-cc` (mappatura costi lavoro), `usali-movimenti` (righe Movimenti Attivi per struttura), `usali-fnb` (reparti cedolini → punto vendita della scheda Food & Beverage)
**Budget**: `budget-previsione` (AdminBudgetPrevisione — correttivi e parametri della proiezione fine stagione)
**Statistiche Produzione**: `prod-categorie` (ProdCategorie), `prod-mapping` (ProdMappingDettagli — mapping testo Welcome→categoria)
**Cash Flow**: `tes-conti`, `tes-categorie`, `tes-regole`, `tes-soglie`, `tes-affitti` (rate in data e %), `tes-interventi`, `tes-advertising` (advertising con carta e fornitori pagati con carta), `tes-ricorrenti`, `tes-mutuo`, `tes-fiscale`, `tes-previsione` (crescita uscite e scenari) (tutti in `pages/admin/AdminTesoreria.jsx`)
Stagioni: `GET /hotels/{code}/seasons/{year}`, `POST /hotels/{code}/seasons` (upsert).
Dati test: flag `is_test`; `GET|DELETE /admin/test-stats|test-data` (Revenue: 410, spostato in v5 da v4.63.0), `GET|DELETE /dipendenti/admin/test-stats|test-data`.

**Sidebar collassabile** (luglio 2026, troppi gruppi/voci per stare tutti espansi): ogni gruppo si
apre/chiude cliccando il titolo, più due bottoni "Espandi"/"Comprimi" in cima per tutti i gruppi
insieme. Stato in `localStorage('admin_sidebar_collassate')` (Set di nomi gruppo collassati). Default
al primo accesso (nessun localStorage): tutti chiusi tranne il gruppo della sezione corrente, così la
voce attiva resta visibile senza dover già sapere di aprire qualcosa. Se si naviga verso una sezione
il cui gruppo è chiuso (es. link diretto da un'altra pagina), quel gruppo si riapre automaticamente
senza toccare lo stato degli altri. Aggiungere un nuovo gruppo in `SEZIONI` non richiede altro codice:
eredita comportamento e persistenza automaticamente.


## Accessi agenti AI — chiavi API (v4.38.0)
Gli agenti AI (bot Grok con più ruoli: revenue manager, receptionist, contabile; in futuro Claude) leggono i
dati via API invece di usare l'interfaccia da un "PC virtuale" (lento e costoso in token).
- Tabella `api_keys` (modello `ApiKey` in `revenue.py`): utente collegato, nome, prefisso visibile, **solo
  hash SHA-256** della chiave (in chiaro mostrata una volta alla creazione), `attiva`, `scade_il` (ultimo
  giorno valido, NULL = senza scadenza), `ultimo_uso` (aggiornato al più ogni 5 minuti), `scritture`
  (codici delle scritture concesse, vuoto = sola lettura).
- Autenticazione: header `X-API-Key: hos_…` in alternativa al Bearer JWT (`_leggi_utente_da_token` in
  `auth.py`). La chiave vale come il suo utente → valgono ruolo e override per utente dei moduli.
- **Sempre sola lettura**: con una chiave ogni metodo diverso da GET/HEAD/OPTIONS → 403, qualunque permesso
  abbia l'utente. **Mai valida sugli endpoint admin** (`richiedi_admin` la rifiuta) e non si può creare per un
  utente admin. Quindi anche i dati esposti solo da endpoint admin (es. costo del lavoro in Home) restano fuori.
  Eccezione: `richiedi_admin_o_agente` (admin con login oppure qualsiasi chiave API) sulle letture dello
  scadenziario Attività (`GET /attivita`, `/riepilogo`, `/export`, v4.55.3); vale per tutte le chiavi attive.
- **Scritture concesse alla singola chiave (v4.56.0)**: `SCRITTURE_AGENTI` in `auth.py` = codice → (descrizione,
  {(metodo, "modulo.funzione" dell'endpoint)}); si concedono in Admin → Agenti AI (casella alla creazione o nella
  colonna Scritture). Una chiave scrive solo sulle route della scrittura concessa (identificate dalla funzione,
  perché nei sotto-router la route conosce solo il percorso relativo); l'endpoint usa
  `richiedi_admin_o_scrittura_agente(codice)` (admin con login oppure chiave con quel codice; con cache, così i test
  la sostituiscono) e può restringere ancora. Oggi solo `produzione_utenze`: `PUT /produzione/occupazione-consumi`,
  con la chiave solo le voci `utenze_kwh`, `utenze_acqua_m3`, `utenze_gas_smc` (altre voci → 403); `modificato_da` =
  utente della chiave. Per dare una scrittura a un solo agente serve una chiave sua. Nuova scrittura: codice in
  `SCRITTURE_AGENTI` + dipendenza sull'endpoint + test (il test verifica che la funzione indicata esista).
- Endpoint (admin): `GET|POST /admin/chiavi-api`, `GET /admin/chiavi-api/scritture` (elenco concedibile),
  `PUT /admin/chiavi-api/{id}/scritture`, `POST /admin/chiavi-api/{id}/revoca` (non si riattiva).
- Utente in uso: `agente-ai` (viewer, password casuale mai usata, override Cash Flow = vede; Dipendenti
  visibile come per tutti i viewer: scelta dell'utente, 27/11/2026, la usa il bot contabile). Una sola chiave
  condivisa dagli agenti Grok («Grok Bot», sola lettura); la chiave la usa solo il titolare. Per il bot Contabilità
  una chiave dedicata con la scrittura `produzione_utenze` (richiesta del 07/12/2026).
- Per l'agente: indirizzo pubblico `VITE_API_URL`, elenco endpoint in `/openapi.json`.
- Fase B: `GET /agenti/revenue/settimanale` (v4.39.0, dettagli in `revenue.md`); altri agenti da fare. Fase C: server
  MCP per Grok/Claude sugli stessi strumenti.
- Test: `tests/test_chiavi_api.py`.

## Camere e tabelle condivise (spostato da CLAUDE.md il 05/12/2026)
- Tabella `rooms`: code PK, hotel_id FK, struttura_code, tipo_risorsa, nome_tipo, posti_letto, piano, attiva, note.
  Endpoint `GET|POST /rooms/`, `GET|PUT|DELETE /rooms/{code}`. UI Admin → Comune → Hotel e camere (`?s=hotel-camere`):
  niente Elimina, una camera dismessa/virtuale si **disattiva** (continua a risolvere la struttura degli addebiti,
  esclusa dalle camere a zero di Ricavi camere). Codice e struttura non modificabili.
  DPH ha 45 righe = 43 camere + 2 virtuali OVER (`SOL`, `LUNA`).
- `tipi_pagamento` in `models/shared.py` (codice unique, descrizione, categoria, attivo, ordine), router
  `GET|POST|PUT /lookup/tipi-pagamento`.
