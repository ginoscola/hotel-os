# Modulo Forecast & OTB — riferimento

**Questo file = regole valide oggi.** Storie dei bug, prove e scelte scartate: `forecast-diario.md`.

## Scritture spostate in HotelOS v5 (v4.66.0, 24/12/2026)
Import Welcome (disdette e non disdette), eliminazione degli import, correzioni ed eliminazioni delle prenotazioni,
ripristino delle escluse, dati di test delle prenotazioni e **Maturato** si fanno **solo in HotelOS v5**
(`/m/forecast`). Nella classica `POST /prenotazioni-cancellate/import`, `DELETE /import/{id}`, `PUT|DELETE /{id}`,
`DELETE /escluse/{id}`, `DELETE /admin/test-data` e `PUT|DELETE /forecast/maturato` rispondono **410** con il rimando
(`MESSAGGIO_PRENOTAZIONI_V5`, `MESSAGGIO_FORECAST_V5`); letture, report, Pace e Riepilogo restano. Schede Maturato e
Importa Welcome in sola lettura con il link a v5; dettaglio Cancellazioni senza modifica/eliminazione. Budget mensile
e pickup % del Riepilogo restano modificabili qui (v5 non li usa: il forecast di v5 viene dal modulo Budget).
Il parser `services/prenotazioni_parser.py` resta (copiato in v5); le regole sotto valgono anche per v5.

## Forecast e OTB
- OTB da `daily_revenue` (per `snapshot_date`); Consuntivo = snapshot più recente per ogni data.
- Maturato = override manuale dell'OTB, un record per (hotel_id, anno, mese); Pickup = % su base (maturato se
  presente, altrimenti OTB). Valori derivati dal Maturato in viola `colors.accent` (colonna, forecast, linea nel Pace).
- Tabelle `forecast_maturato`, `forecast_budget`, `forecast_pickup_config`: UNIQUE (hotel_id, anno, mese).
- Endpoint `GET /forecast/summary?anno=&hotel_code=` (`all` = aggregato), `GET /forecast/pace`,
  `PUT /forecast/maturato|budget|pickup-config`, `DELETE /forecast/maturato/{id}`.
- La vecchia stima delle cancellazioni da confronto di snapshot è stata **tolta** (saldo netto per data: sottostimava
  molto). Codice nella history git se servisse.

## Prenotazioni Welcome (tab "Cancellazioni" e "Importa Welcome")
⚠️ **La tabella `prenotazioni_cancellate` contiene anche prenotazioni non disdette**: colonna `cancellata` (default
true). Semantica reale: "prenotazioni importate da Welcome". Modelli `PrenotazioneCancellataImport`/
`PrenotazioneCancellata` in `models/prenotazioni.py` (migrazioni `prenot001…008_2026`). Una riga = una camera.

### Formati (`services/prenotazioni_parser.py`, `parse_csv()` sceglie il formato)
- **"Elenco Prenotazioni"** (formato principale): CSV con **punto e virgola** (intestazione "Codice prenotazione") o
  **XLSX** (byte `PK`); date italiane, virgola decimale; `_num_it()`/`_parse_data_it()` accettano stringhe e tipi Excel.
  Ha codice prenotazione (`numero_prenotazione`) e data di cancellazione nativi; filtrato in Welcome per **arrivo**,
  anche tutta la stagione e tutti gli hotel insieme (`Ubicazione`). `mese`/`anno` dell'upload sono solo etichette
  (`mese` facoltativo → "Intera stagione"), nessun controllo sulle date.
  Contiene **versioni storiche** della stessa prenotazione: per (codice, camera) si tiene la riga con `Data
  cancellazione` più recente; camere diverse = camere distinte. Dedup solo **dentro lo stesso file**: prima di passare
  a import settimanali va risolto il caso delle versioni tra import diversi.
  `Data cancellazione` vuota è legittima (file "non disdette"). `trattamento` è `text` senza limite: con la
  tariffa assicurata **BeSafe** (da novembre 2026) Welcome ci mette la descrizione dell'assicurazione (151 car.) al
  posto del trattamento; `canale_vendita` e `tipo_camera` `varchar(255)` (`prenot009_2026`).
  Riga intera salvata in `dati_grezzi` (JSON, date serializzate da `_serializza_grezzo()`), mai modificata.
- **"PrenotazioniWeb"** (vecchio): senza ID né data cancellazione (colonne facoltative "Codice Prenotazione" e "Data
  cancellazione" con il nome di Welcome, se compilate a mano); `mese`/`anno` validano `data_prenotazione` (avviso, non
  scarto). `data_rilevata` = data del primo import che vede la riga (mostrata con "~").
- Chiave di dedup DB `uq_prenotazione_cancellata_dedup`: is_test, hotel, codice_ota (`''`, non NULL), data
  prenotazione, arrivo, partenza, tipo camera, importo, cliente, **pax**. Dopo un import con più camere per
  prenotazione verificare `n_inserite` contro le righe attese.

### Import e correzioni
- `POST /prenotazioni-cancellate/import?mese=&anno=&is_test=&tipo=disdetta|non_disdetta&on_conflict=salta|aggiorna`
  (admin, CSV o XLSX). `tipo` decide `cancellata` (mai dedotto dal contenuto); è nella UNIQUE dell'import.
- Identità per il reimport (solo Elenco Prenotazioni) = (hotel_code, numero_prenotazione, tipo_camera), indipendente
  dall'importo: nuova → inserita; `modificato_manualmente` → **mai toccata** (`messaggi_bloccate`); altrimenti salta o
  aggiorna (tutti i campi tranne identità e `data_rilevata`; anche `cancellata`). Risposta `n_aggiornate`,
  `n_bloccate_modificate`.
- `PUT /prenotazioni-cancellate/{id}` (admin, `modificato_manualmente`, `notti` ricalcolate dal server),
  `DELETE /{id}?conferma=true`, `GET /import/storico`, `DELETE /import/{id}?conferma=true`, `GET|DELETE /admin/test-stats|test-data`.
- **Prenotazioni escluse** (`prenotazioni_escluse`, `prenot010_2026`): `DELETE /{id}` di una riga con codice Welcome la
  mette tra le escluse (hotel, codice, camera); ogni import successivo le scarta (`n_escluse` nell'esito), perché una
  disdetta resta per sempre negli export Welcome. Elenco e "Ripristina" in fondo a "Importa Welcome"
  (`GET /escluse`, `DELETE /escluse/{id}?conferma=true`). Eliminare un **import intero** non crea escluse.
  Prime escluse: le prove CLB 6255 e 6262 (09/12/2026).
- Dopo import ed eliminazione di un import si chiama `aggiorna_caparre()` del Cash Flow (incrocio caparre ↔ ospiti).
- `created_at` serializzato come data pura (`.date().isoformat()`): `formatDataIt()` non legge un datetime completo.

### Consultazione
- **Filtri per anno di `arrivo`** (stagione), mai di `data_prenotazione`. `_applica_filtri(..., cancellata=True)`
  default = solo cancellate per `/report`, `/`, `/canali`; `/tasso-cancellazione` usa `cancellata=None`.
- `GET /report?anno=&hotel_code=&canale(i)=&arrivo_da/a=&prenotazione_da/a=` (aggregati `per_mese`, `per_mese_arrivo`,
  `per_giorno`, `per_giorno_arrivo`, per hotel e canale); `GET /?…&q=&ordina_per=&direzione=&pagina=` (righe; ricerca
  ILIKE su testo, numeri/date castati e `dati_grezzi`; ordinamento con whitelist `_COLONNE_ORDINABILI`);
  `GET /canali` (senza applicare il filtro canale stesso); `GET /tasso-cancellazione` (per mese, giorno, canale; su
  conteggio e importo con `_tasso_dict()`; tasso del periodo sui totali, mai media dei tassi). `canali` = stringa
  separata da virgole (`_parse_canali()`).
- Mesi in ordine di **anno commerciale ott → set** (`_MESI_ORDINE_COMMERCIALE`); range giornaliero = min/max delle
  righe filtrate. Pulsante "Anno com. {anno}" imposta le quattro date a 1/10 anno prima – 30/9.
- Frontend (`Forecast.jsx`): tre grafici (per mese di prenotazione, di arrivo, tasso) con toggle Mensile/Giornaliero
  (`localStorage('cancellazioni_vista_periodo')`, giornaliero = linee) e Prenotazioni/Fatturato
  (`'cancellazioni_vista_metrica'`), card KPI con la colonna dei toggle accanto, tabella per canale con "% Disdette"
  (tasso su conteggio). Filtro Struttura indipendente dal selettore hotel in cima (come `TabPace`); filtro canale a
  **scelta singola** (le checkbox multiple sono state scartate dall'utente). Tab "Importa Welcome" separata (solo admin).
- Testo della legenda sempre nero (`legendaNeutra`: `formatter` su `<Legend>`).
