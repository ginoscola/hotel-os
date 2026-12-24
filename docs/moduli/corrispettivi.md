# Modulo Corrispettivi — riferimento

Registro fiscale di scontrini e fatture, chiusure RT, cassa contante, analisi ricavi, comandi stampante RT.
**Questo file = regole valide oggi.** Storie dei bug, prove sui dati e casi reali: `corrispettivi-diario.md`.

## Registro spostato in HotelOS v5 (v4.67.0, 24/12/2026)
Import della lista conti Welcome, eliminazione degli import, correzione dei documenti, incassi di Maremosso e Buona
Onda, pregresso MMS/BON e dati di test si fanno **solo in HotelOS v5** (`/m/corrispettivi`, un modulo un
proprietario). Qui `POST /import`, `DELETE /import/{id}`, `PUT /documenti/{id}`, `POST /manuali`,
`PUT|DELETE /incasso-storico` e `DELETE /admin/test-data` rispondono **410** con il rimando
(`MESSAGGIO_CORRISPETTIVI_V5` in `corrispettivi_shared.py`); letture ed export invariati. Schede Import, Dati di test,
Scontrini/Fatture (niente "Modifica") e inserimento MMS/BON dei Giornalieri in sola lettura con il link a v5.
**Cassa e chiusure RT (v4.68.0, 24/12/2026)**: anche movimenti di Cassa, chiusure RT a mano, import CORRISP.xml (da PC o
dalla stampante) ed eliminazioni si fanno solo in v5; qui `POST|PUT|DELETE /cassa/movimenti` e `POST|DELETE
/rt-chiusure*` → 410, schede Cassa e Controllo RT in sola lettura. **Eccezione**: "Pagata in contanti" del Cash Flow
(`tesoreria_contanti`) scrive ancora un'uscita in `cassa_movimenti`, finché il Cash Flow resta qui.
**Restano qui**: comandi della Stampante RT (nessun dato scritto; anche in v5) con la gestione in Admin, e Analisi Ricavi
(Tappa C). I parser Excel e CORRISP.xml sono copiati in v5 (`parser.py`, `corrisp_xml.py`): test di v5 segnalano se le
copie divergono.

## Struttura del codice
- Backend (prefix `/corrispettivi`): `routers/corrispettivi.py` (aggregatore, solo `include_router`),
  `corrispettivi_shared.py` (`STRUTTURE_HOTEL`, `NOME_STRUTTURA`, `_to_float`, `_d`… — importare da qui, non
  ridefinire), `_import`, `_documenti`, `_report`, `_rt`, `_cassa`. Parser `services/corrispettivi_excel_parser.py`,
  `services/corrisp_xml_parser.py`, competenza `services/corrispettivi_competenza.py`.
- Frontend `Corrispettivi.jsx` = solo tab bar (tab in `localStorage('corrispettivi_tab')`): Import | Giornalieri
  (drawer cella → documenti) | Scontrini | Fatture | Penali | Riepilogo Fatturati | Totali | Cassa | Controllo RT |
  Stampante RT | Analisi Ricavi | Dati di test. Helper condivisi in `utils/corrispettiviHelpers.js` (`STRUTTURE_HOTEL`,
  `NOMI`, `NOME_CAT`, `isAdmin`, `fmtD`, `meseNome`, `primoGiorno`/`ultimoGiorno`, `giornoSettimana`,
  `applyToggle`/`fmtToggle`): un helper usato da più tab va lì. File: `TabImport`, `TabDocumenti` (+ `ModalModifica`,
  `PerHotelView`, `CameraCell`), `TabGiornalieri` (+ `DrawerDocumenti`, `ModaleIncassoManuale`), `TabTest`,
  `TabFatturati`, `TabTotali`, `TabCassa`, `TabControlloRT` (+ `FormRT`), `TabPenali`, `TabAnalisiRicavi`, `TabStampanteRT`.
- "Controllo RT" (riconciliazione con le chiusure) e "Stampante RT" (comandi hardware) sono sezioni distinte.

## Contesto fiscale (non modificare senza capire)
- Scontrini (SC/SCA → RT + AdE) e fatture (F → SDI) sono registri separati per legge.
- **Imponibile = lordo / (1 + aliquota)**, mai `lordo − iva`.
- **Caparre (CP, FD) escluse** (doppio conteggio IVA), salvate con `tipo='escluso'` per audit.
- CHECK giornaliero: totale scontrini = chiusura RT trasmessa.
- DPH/CLB/INT da Excel Welcome; MMS/BON inserimento manuale, IVA 10%.

## Import Excel Welcome
- Formato riconosciuto dalle colonne: **base** (18) o **esteso** (36: tassa di soggiorno, data annullamento, sigla,
  numero scontrino…). `tassa_soggiorno` esatta dal formato esteso (NULL nel base; lì TS inferita da IVA×11).
- Suffisso `{prefisso}-{tipo}`: D→DPH, C→CLB, I→INT; SC/SCA scontrino, F fattura, CP/FD/altri escluso.
- **Categoria IVA** (`_determina_categoria()`, ±0,5%): arrangiamenti ≈10%, shop ≈22%, tassa_soggiorno ≈0% con imponibile
  > 0, penali ≈0% con imponibile = 0, altro. Annullamenti: `abs(imponibile)`. Formato esteso: colonna TS = 0 → penali;
  importo esente > `SOGLIA_MAX_TASSA_SOGGIORNO` (100 €) → penali (anche nel base).
- ⚠️ **Categoria mai ricalcolata dopo l'import** (nessun endpoint di ricalcolo): se cambia `_determina_categoria()` i
  documenti vecchi restano come sono. Diagnosi: rieseguire la funzione con i valori della riga; correggere a mano con
  `PUT /documenti/{id}` (se i casi diventano tanti, fare come `ricalcola-categorie` di Produzione).
- `tipo_pagamento` = **testo grezzo completo** della colonna Pagamenti ("Contante 8,00 € / Bancomat 300,00 € /"), mai
  troncato al primo metodo. Se un report di pagamento torna strano, controllare prima questo.
- **Idempotenza**: `on_conflict=salta` (ON CONFLICT DO NOTHING, default) | `aggiorna` (protegge
  `modificato_manualmente`). `DELETE /import/{id}`: rimuove i non modificati, scollega i modificati.
- UNIQUE `corrispettivi_documenti` (struttura_code, data_documento, numero, suffisso, camera, codice_prenotazione,
  numero_scontrino). ⚠️ Welcome dà `numero=0` a **tutti** gli storni/annulli non numerati del giorno: non è un
  identificativo. **Mai togliere il vincolo**, semmai estendere la chiave (nel formato base manca `numero_scontrino`).
- Correzione manuale solo con `PUT /documenti/{id}` → `modificato_manualmente`, originali in `*_originale`.

## Data di competenza (acconti prima dell'arrivo)
- `data_competenza` (NULL = `data_documento`): scontrino/fattura con `maschera_conto='Acconto'` e arrivo successivo →
  `data_competenza = arrivo`. Calcolata all'import; correggibile in "Modifica scontrino" (necessario nel formato base).
  Acconti emessi durante il soggiorno non si spostano. Fiscalmente resta il giorno dello scontrino.
- **Per competenza**: Riepilogo Fatturati (default, export `?competenza=true`, `acconti.verso_anni_successivi/
  da_anni_precedenti`), USALI CE (`_ricavi_ristorante`, `_somma_penali_corrispettivi`), F&B (`_carica_corrispettivi`).
- **Per data documento**: giornalieri, Controllo RT e `report_fatturati()` chiamato dall'interno (IVA, KPI e previsione
  Cash Flow, WAVE, Analisi Ricavi). `report_fatturati` testa `competenza is True` (nelle chiamate interne il default è
  un oggetto `Query`).

## Tabelle
- `corrispettivi_manuali`: UNIQUE (data_giorno, struttura_code) **senza `is_test`** → `POST /manuali` risponde 409 se
  esiste un record con `is_test` diverso. **Nei test manuali usare date fuori stagione** (gennaio). Colonne facoltative
  `incasso_contante/bonifico/assegno/elettronico`: MMS/BON incassano **solo contante ed elettronico**; si inserisce il
  totale e la quota elettronica, contante = differenza; `arrangiamenti_lordo` ricalcolato dal backend come somma.
- `corrispettivi_incasso_storico` (una riga per struttura, anno, is_test): ripartizione una tantum del pregresso
  MMS/BON fino a `data_a` (inserita a settembre 2026, nessun pannello UI: `PUT|DELETE /incasso-storico`). Usata solo da
  `_calcola_pagamenti`, distribuita sui mesi in proporzione agli incassi (`_distribuisci()`).
- `rt_chiusure`: UNIQUE (data_chiusura, rt_code); **RT1 = DPH + CLB, RT2 = INT**. `modificato_manualmente` protegge
  (righe prima di luglio 2026 tutte protette). Campi XML nullable: `progressivo`, `imponibile_10/22`, `imposta_10/22`,
  `esente_n1`, `tassa_soggiorno_nrs`, `num_documenti`, `pagato_contanti/elettronico`; `menu_diretto` (solo RT1).
- `cassa_movimenti`: vedi Cassa.

## Endpoint principali
- `POST /import?is_test=&on_conflict=`; `GET /scontrini`, `/fatture`, `/penali` (su `_lista_documenti()`; penali con
  `escludi_zero`: il fallback di categoria dà "penali" anche a documenti a 0 €, che restano visibili solo da
  Scontrini/Fatture); `POST|GET /manuali`; `PUT|DELETE /incasso-storico`.
- `GET /report/giornaliero` (sempre lordo) + `GET /export/giornaliero` (solo xlsx, pulsante proprio, titolo con IVA
  inclusa/esclusa, bordo a inizio di ogni struttura).
- `GET /report/fatturati?anno=&lordo=&competenza=` (tassa di soggiorno esclusa: transito verso il Comune; annullati esclusi).
- `GET /report/totali` + export (riusa `report_giornaliero()`: **annullati inclusi**, quindi può differire dal
  Riepilogo; IVA e TS tolte lato server).
- `GET /report/tipo-incasso` + `GET /export/tipo-incasso` (4 categorie: Contante/Bonifico/Assegno/Pagamento
  elettronico, `METODO_A_CATEGORIA_INCASSO` fisso); `GET /report/pagamenti` (metodi grezzi, usato solo da
  `home.py::_perc_contante`). Entrambi da `_calcola_pagamenti()`.
- `GET /check?lordo=`: netto calcolato **lato server** (il chiamante deve passare `lordo`).
- RT: `POST|GET|DELETE /rt-chiusure`, `POST /rt-chiusure/import-xml` (più file), `POST /rt-chiusure/import-da-stampante`,
  `GET /rt-chiusure/riepilogo-stagione?anno=`. Export penali `/export/penali?formato=`.
- Export generici `_xlsx_tabella`/`_csv_tabella`/`_pdf_tabella`/`_risposta_tabella` in `corrispettivi_documenti.py`
  (parametri facoltativi `larghezze_pdf`, `numeriche_pdf`), riusati da Tesoreria.

## Toggle IVA
Backend restituisce sempre lordi; `applyToggle()` lato client (`localStorage('corrispettivi_lordo')`). Eccezioni con
netto lato server: `/check`, `/report/totali` e relativi export. Se un endpoint accetta `lordo`, verificare che il
chiamante lo passi sempre.

## Forme di pagamento (`_calcola_pagamenti`)
- `pagato = totale_lordo + deposito − sospeso` (TS non sottratta). **`deposito` è quasi sempre ≤ 0** = caparra
  incassata su un documento precedente; riga "Caparra" = −deposito. Il campo `incassato` di Welcome non è affidabile.
- Se il testo riporta importi per metodo, `pagato` si distribuisce sui metodi citati (solo se la loro somma ≠ 0,
  altrimenti tutto al metodo citato); il **residuo** `pagato − somma importi` va nella riga "Caparra".
- Invariante: totale del report = `SUM(totale_lordo)` (documenti + manuali MMS/BON). Diverge di proposito dal
  Riepilogo Fatturati (che esclude la TS).
- MMS/BON con ripartizione → nelle categorie vere ("Pagamento elettronico" come riga propria nel report grezzo); senza
  → riga informativa "MMS / BON (manuale)".
- Riepilogo Fatturati: grafico mensile Per attività (5 casse) / Per struttura fisica (`GRUPPI_FISICI`: Du Parc =
  DPH+MMS, Club = CLB, International = INT+BON, calcolo client) / Hotel vs Ristoranti; tabella "Forme di pagamento".

## Cassa contante di gruppo (`TabCassa.jsx`, `corrispettivi_cassa.py`)
- Cassa = saldo iniziale + contante incassato − versamenti in banca + rettifiche (con segno), un unico saldo di gruppo.
- `cassa_movimenti.tipo`: `saldo_iniziale` (al 1° del mese, vale il più recente con anno ≤ anno richiesto),
  `versamento` (positivo, sottratto), `rettifica` (± : un'uscita di contante, es. fornitore, è una **rettifica
  negativa**, non un versamento). Negativi su versamento/saldo iniziale → 400 (`_parse_body()`); il form normalizza.
- `GET /cassa/riepilogo?anno=` → `riepilogo_cassa()`: contante incassato = `report_tipo_incasso()['Contante']` (non
  riaggregato). Il contante include la TS pagata in contanti.
- Le uscite di contante possono essere collegate a fornitori/fatture dal Cash Flow (`tesoreria_contanti`, FK
  CASCADE); card "Uscite di contante ai fornitori" (solo admin). Funzioni lette dal Cash Flow: `riepilogo_cassa()`.

## Chiusure RT e CORRISP.xml
- **Totale trasmesso** = Σ (`ImportoParziale` − `TotaleAmmontareAnnulli` + imposta ricalcolata sul netto) per le
  righe con aliquota + Σ `ImportoParziale` delle righe `Natura` (N1 tassa di soggiorno, N2 penali). `<Ammontare>`
  va ignorato; `<NonRiscossoServizi>` (`tassa_soggiorno_nrs`) non è trasmesso e non entra nei totali. `<Imposta>` può
  essere dentro `<IVA>` o fratello: il parser gestisce entrambe. Campi legacy `totale_10/22` (= parziale + imposta),
  `totale_ts` = `esente_n1`, `totale_penali` = parziale N2.
- **Più chiusure Z nello stesso giorno si sommano** (`somma_dati_corrisp()`, risposta `n_chiusure`).
- `import-da-stampante`: il **backend** legge `http://{ip}/www/dati-rt/{YYYYMMDD}/` (file `*CORRISP*.xml`; ESITO e
  ZREPORT ignorati) con socket grezzo `_get_raw_http()` (3 tentativi): quel server manda header HTTP malformati che
  `fetch()` e `httpx` rifiutano. IP da `Hotel.rt_printer_id → RtPrinter.ip`. Upsert condiviso `_upsert_rt_chiusura_da_xml()`.
- `esente_n1` va tenuto allineato a `totale_ts` anche nel salvataggio manuale. Alert TS: `esente_n1` multiplo della
  tariffa (`TARIFFA_TS_PER_PERSONA`): RT2 2,00 €, **RT1 0,50 €** (MCD tra Du Parc 2,50 e Club 2,00) → `n1_non_quadra`.
- **Confronto RT–PMS**: `delta = totale_giorno − (pms.totale + menu_diretto)` (inserimenti da Menu del ristorante,
  solo RT1, lordo 10%, sommati al lato PMS). Somma mese (client) e stagione (`riepilogo_stagione_rt()`, stagione più
  ampia degli hotel della cassa); `_somma_rt_pms()` somma il PMS **solo nei giorni con una chiusura RT**; PMS con
  annullati inclusi come `_pms_agg()`. Δ: positivo verde, negativo rosso, ≈0 ✓.
- `FormRT` precompila i sotto-campi da `GET /rt-chiusure` (prop `resetKey` = data).
- ⚠️ Chiusura fatta il giorno dopo: i sotto-campi XML possono finire sulla data sbagliata (sintomo: `imponibile_10 +
  imposta_10` di D = `totale_10` di D−1 per più giorni) → ricopiarli sul giorno giusto.

## Totali (`TabTotali.jsx`)
Prospetto annuale mese × struttura in due tabelle (Scontrini RT e Fatture; righe DPH, MMS, CLB, INT, BON), toggle IVA
globale e toggle TS propria (`localStorage('corrispettivi_totali_con_ts')`).

## Analisi Ricavi (CSV PassBI, prefix `/analisi-ricavi`)
- Tabelle `trattamenti_classificazione` (codice, nome_display, categoria, escludi, ordine, colore),
  `analisi_ricavi_imports`, `_trattamenti`, `_reparti`. Parser: encoding utf-8-sig → utf-8 → latin-1, `_pulisci_valore()`.
- Codici `escludi=true` ridistribuiti in proporzione a query-time (`_applica_ridistribuzione()`).
- Endpoint: `POST /import`, `/import/sovrascrivi`, `GET /import/storico`, `DELETE /import/{id}`, `GET /trattamenti`,
  `/reparti` (`revenue_module` solo mese singolo), `/gruppo` (`mese_fine` per range), `GET|POST|PUT /classificazione`,
  `GET /export` (riusa i get, `_aggrega_per_categoria()` = `bycat` del frontend; niente colonna Δ Revenue dei
  trattamenti, che è un segnaposto).
- Vista Gruppo: colonne **MMS/BON** dai corrispettivi manuali (riga `RIGA_RISTORANTI_MANUALI`, distinta dalla riga
  'Maremosso' di PassBI = addebiti in camera). Terza tabella "Reparti ripartiti sui Corrispettivi"
  (`_reparti_su_corrispettivi()`): totale `report_fatturati()` di ogni hotel ripartito sui reparti PassBI **di
  quell'hotel**; IVA esclusa = netto reale (`netto_corrispettivi`).
- Valori PassBI sempre IVA inclusa, senza aliquota: IVA esclusa = **presunta al 10%** su tutto (avviso a video);
  modifiche inline in vista netta rimoltiplicate ×1,10 (`aLordo()`).
- Frontend: hotel [DPH][CLB][INT][Gruppo], mese con frecce (default mese precedente), Range, dettaglio/macrocategorie,
  Δ Revenue (solo hotel). Colori DB → `CATEGORIA_COLORI` → palette. Admin `corr-classificazione`.

## Stampante RT (Epson FP-81 II, `TabStampanteRT.jsx`)
- Comandi X/Z via SOAP a `fpmate.cgi`, **diretti browser → stampante** (nessun CORS). `fetch()` con
  `Content-Type: text/plain` e nessun header custom: un preflight OPTIONS farebbe stampare due volte.
- "Stato stampante" = solo raggiungibilità (`fetch(http://{ip}/, {mode:'no-cors'})`), nessun comando fiscale.
- Tabella `rt_printers` (id, nome, ip univoco; condivisibile: DPH + CLB sullo stesso IP), `hotels.rt_printer_id`;
  `routers/rt_printers.py` (scrittura admin), Admin `corr-rt-stampanti`. Badge VPN se IP fuori da `192.168.100.x`.
- Z (irreversibile) solo per admin **lato interfaccia** (nessuna protezione di rete), conferma abilitata dopo 2 s
  (`CONFERMA_Z_DELAY_MS`); provare prima con Report X.
