# Modulo Statistiche Produzione — riferimento

Route `/statistiche-produzione`, modulo `produzione`. Import analitico riga per riga di **StatisticheProduzione.xlsx**
(Welcome): un record per addebito. Registro **gestionale**, distinto da quello fiscale di Corrispettivi (nessun
controllo incrociato). **Questo file = regole valide oggi.** Storie dei bug e prove: `produzione-diario.md`.

## Importazione spostata in HotelOS v5 (v4.64.0, 23/12/2026)
L'import di StatisticheProduzione.xlsx e i dati di test si fanno **solo in HotelOS v5** (Produzione → Import /
Dati di test). Qui `POST /produzione/import` e `DELETE /produzione/import/{id}` rispondono **410** con il rimando
(`MESSAGGIO_SPOSTATO` in `produzione_import.py`); le schede Import (rimando + storico in lettura) e Dati di test
(rimando). La logica resta in `importa_file()`, usata dai test per caricare i dati.
Dalla 4.64.1 anche **categorie, mapping e ricalcolo** si modificano solo in v5 (Produzione → Categorie / Mapping): qui
POST/PUT `/produzione/categorie`, POST/PUT/DELETE `/produzione/mapping-dettagli` e `POST /produzione/ricalcola-categorie`
rispondono 410 (`MESSAGGIO_IMPOSTAZIONI_V5` in `produzione_report.py`), Admin → Categorie e Mapping mostrano il
rimando; le letture restano. Resta scrivibile qui Occupazione e Consumo (il PUT serve anche alla chiave API degli
agenti per le utenze, fino ai token di v5).

## Struttura
- `StatisticheProduzione.jsx` = tab router: Import, Produzione giornaliera, Analisi canali, Analisi trattamenti,
  Analisi tipo ospite, Report mensile, Conteggio pasti, Ricavi camere, Occupazione e Consumo, Dati di test. Toggle IVA
  globale `localStorage('produzione_lordo')` tranne Import, Conteggio pasti, Occupazione e Consumo, Dati di test
  (`TAB_SENZA_TOGGLE_IVA`).
- Backend prefix `/produzione`: `produzione.py` (aggregatore), `produzione_shared.py`, `_import`, `_report`, `_export`,
  `_ricavi_camere`, `_occupazione`. Parser `services/prod_parser.py`. Helper frontend `produzioneHelpers.js`
  (`campoValore()`, `meseAnnoPrecedente()`).

## Import
- Colonne reali Welcome: `Reparto` → descrizione, `VoceAddebito` → sotto_descrizione, `Articolo` →
  dettaglio_originale, `Risorsa` → camera (su ogni riga), `UbicazioneRisorsa` → struttura (fallback), `Totale` →
  prezzo_lordo (= imponibile + IVA), `prezzo_netto = Totale − Commissione`.
  ⚠️ **`ParametroMercato` → `segmento` e `ParametroSegmento` → `tipo_ospite`** (scambiati rispetto al nome): ricontrollare
  se Welcome cambia l'export.
- Struttura dalla camera (`utils/struttura_resolver.py`): tabella `rooms` (precaricata una volta con
  `carica_mappa_rooms()`) → prefisso camera (D/C/I, speciali AIRE/AGUA/TIERRA/FUEGO → DPH) → nome struttura del file.
- **Chiave anti-duplicati `prod_righe` = (is_test, `oid_welcome`)** (Oid univoco di Welcome per addebito); righe
  senza Oid scartate (`n_righe_escluse`). Nessuna tupla di campi: con ospite vuoto righe distinte collidevano.
- `POST /produzione/import`: 409 se stesso file + stesso periodo (UNIQUE `prod_imports` (data_da, data_a, nome_file)
  controllato prima dell'insert); inserimento a blocchi di 500 (`CHUNK_SIZE`). Un mese (~13.000 righe) ~12 s: se il
  browser va in timeout, controllare `GET /produzione/import/storico` prima di ricaricare.
  `DELETE /produzione/import/{id}?conferma=true` per qualunque import (cascade).
- `trattamento` è `text` senza limite (`prenot009_2026`): con la tariffa assicurata **BeSafe** Welcome ci mette la
  descrizione dell'assicurazione al posto di BB/HB. Le righe BeSafe finiranno in una voce di trattamento a parte
  (Conteggio pasti, Ricavi camere per trattamento): da decidere come trattarle con i primi dati 2027.
  ⚠️ `v_prod_report` legge le colonne di `prod_righe`: per cambiarne il tipo va eliminata e ricreata nella migrazione.
- **Riassetto**: `Articolo`='Riassetto' → `is_riassetto=true`, salvate ma escluse dai report.
- File di prova `uploads/StatisticheProduzione.xlsx` (giugno 2026, 487 righe valide).

## Categorie e mapping (configurabili)
- `prod_categorie` (code, name, includi_report, ordine, colore, attivo, `tariffa_riferimento`) +
  `prod_dettaglio_categoria` (testo `Articolo` → categoria, case-insensitive ma **spazi interni contano**;
  `categoria_da_prezzo`; `conta_come_pasto`). Nessun match o categoria disattivata → `altro`. Admin `?s=prod-mapping`
  (`ProdMappingDettagli`): mapping, pannello "Da smistare" (`GET /produzione/altro-da-smistare`). Endpoint
  `GET|POST /produzione/mapping-dettagli`, `PUT|DELETE …/{id}`, `GET|POST /produzione/categorie`, `PUT …/{id}`.
- **Per prezzo**: con `categoria_da_prezzo` il parser sceglie la categoria la cui tariffa divide esattamente il prezzo
  (`_categoria_da_prezzo()`, tariffe alte prima; es. parcheggio hotel 20 € / esterno 13 €).
- ⚠️ **La categoria si scrive all'import**: dopo ogni cambio di mapping lanciare **"Ricalcola categorie righe
  esistenti"** (`POST /produzione/ricalcola-categorie`, admin, `_categoria_id_da_articolo()`).
- `includi_report=false` nasconde una voce da **tutti** i totali (es. `escluso_pensione`: voucher pranzo/cena che
  scontano la quota pasto già nella tariffa). Pattern per qualunque voce "non reale".

## Report
- `query_report()` (`produzione_shared.py`) e la view `v_prod_report` hanno la stessa condizione (`is_riassetto=false AND
  categoria.includi_report=true`): tenerle allineate a mano.
- **Somme nel database**: `somme_per(query_report(...), *chiavi)` (GROUP BY → `{chiave: (lordo, imponibile, iva,
  n_righe)}` Decimal) e `aggrega_somme()`; mese = `MESE` di `produzione_report.py`; settimane ricomposte in Python
  (`settimana_di`); nel GROUP BY le costanti come `literal_column`. Solo `/righe` (drawer) legge riga per riga.
  **Ogni nuovo report su `prod_righe` segue questo schema.**
- Toggle IVA: il backend dà `{lordo, imponibile, iva, n_righe}` esatti, il frontend sceglie il campo (`campoValore()`).
- Export `GET /produzione/export/{dimensione}` e `/export/mensile` (xlsx/csv/pdf, test `TestExportMensile`).
- Produzione giornaliera: con "Tutte le strutture" riepilogo compatto + un blocco per hotel (`BloccoHotel`/
  `TabellaHotel`), non hotel come colonne.

## Conteggio pasti (`TabConteggioPasti.jsx`)
- `GET /produzione/report/conteggio-pasti?anno=&struttura_code=` con `conta_pasti_per()`: **COUNT(*) delle sole righe
  `conta_come_pasto`** (una riga = un pasto; `quantita` non usata). Senza il flag le voci di menu del Mare Mosso
  (mappate in pranzo/cena per il ricavo) gonfierebbero le cene DPH di ~3×.
- DPH/CLB/INT (BON escluso). Colonne Colazione (trattamento + extra, cella espandibile) | Pranzo | Cena; niente IVA
  né export.

## Ricavi camere (`TabRicaviCamere.jsx`, `produzione_ricavi_camere.py`)
- Ricavi per camera nel periodo (default anno solare), hotel `[DPH][CLB][INT][Gruppo]`, vista Per categoria / Per
  trattamento (`localStorage('prod_ricavi_camere_vista')`, `prod_ricavi_camere_hotel`), "Mostra camere a zero" (solo
  camere **attive**), ordine per numero (`_num_camera()`/`numCamera()`) o per totale, ricerca su righe e colonne.
- Dati a **maturato** (notte per notte): sul mese divergono dai Corrispettivi (fatturato alla partenza), riconciliano
  sulla stagione salvo TS, penali e voucher.
- `GET /produzione/ricavi-camere?hotel_code=&data_da=&data_a=&includi_zero=`, `GET /produzione/ricavi-camere/export`.

## Occupazione e Consumo (`TabOccupazioneConsumi.jsx`, `routers/produzione_occupazione.py`)
- Voci × 12 mesi come la maschera del gestionale contabile; DPH = Du Parc + Mare Mosso; BON solo manuale. Voci fisse
  nel codice (`voci_struttura()`).
- Automatiche (mai salvate): Camere Vendibili = `hotel_seasons.total_rooms` × giorni aperti; Camere Occupate / Presenze
  da `produzione_mensile()`; Arrivi da `prenotazioni_cancellate` con `cancellata=false` per mese di arrivo; Colazione e
  Ristorante da `_conta_pasti()` (solo ospiti). Dato mancante → `None`, mai zero.
- Manuali: utenze (kWh, m³, Smc), BON. Tabella `prod_occupazione_consumi` (UNIQUE struttura/anno/mese/voce_code): su una
  voce automatica il valore manuale è una **correzione** (viola `colors.accent`), `valore=null` la toglie.
  `GET|PUT /produzione/occupazione-consumi` (PUT admin, salvataggio all'uscita dal campo).

## Collegamenti
- USALI Movimenti Attivi e F&B leggono `prod_righe` per categoria (`_somma_produzione_categoria()`, `_somma_maremosso()`,
  `_carica_produzione()`); Home usa le somme di Produzione.
