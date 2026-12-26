# Modulo Cash Flow — riferimento

Flusso di cassa di KM di Mare S.r.l. (P.IVA 04569190400): posizione di oggi, consuntivo, scadenzario fornitori,
fatture elettroniche, previsione dei mesi futuri con il fido come soglia, estratti conto fornitori, documenti fiscali.
Modulo `tesoreria`, route `/tesoreria`, Admin gruppo "Cash Flow" (`?s=tes-…`).
**Nome visibile "Cash Flow"** (dal 06/12/2026, prima "Tesoreria"): nel menu arriva da `modules.name`; nei testi scritti
a mano (titolo pagina, gruppo Admin, istruzioni "Cash Flow → …", Attività, messaggi d'errore, titoli degli export) si
scrive "Cash Flow". Codice, route, file, tabelle e classi restano `tesoreria`/`Tesoreria*`.

**Questo file = regole valide oggi.** La storia (perché, prove sui dati, versioni intermedie, numeri di collaudo) è in
`tesoreria-diario.md` (testo integrale fino al 04/12/2026): leggerlo solo se serve il motivo di una scelta.
Specifica originale `prompt_hotelos_tesoreria.md` (root, **fuori da git**: numeri di conto e saldi): ormai superata da
questo file, da consultare solo per requisiti non ancora sviluppati.

## Regole di lavoro
- Prima di scrivere codice (anche un blocco nuovo): strategia, file coinvolti, rischi → **ok esplicito**. Nei dubbi
  (formati, regole, casi limite) **chiedere sempre**, non decidere da soli.
- Dati reali nelle prove: DB di test, poi svuotato. Dati fiscali/contrattuali reali in `app_config`, mai in git.
- A ogni sessione Cash Flow: controllare i criteri della Fase 4 C/D (sotto) e, se raggiunti, dirlo all'utente.

## Stato
| Fase | Contenuto | Stato |
|---|---|---|
| 1 | Conti, import estratti, classificazione, posizione, consuntivo, KPI | ✅ v4.0.0–4.4 |
| 2 | Scadenzario Passcom e abbinamento con la banca | ✅ v4.5 |
| 3 | Previsione: fiscale, affitti, mutuo, ricorrenti, spese straordinarie, scenari | ✅ v4.11–4.14 |
| 4 | A caparre ✅ v4.20–4.21 · B stipendi netti ✅ v4.22 · **C tempi di pagamento, D verifica previsioni: in attesa di dati** | ⏳ |
| 5 | Fatture XML passive (ZIP AdE), debiti da registrare, stima IVA | ✅ v4.24 |
| — | Documenti fiscali PDF (v4.41–4.42), estratti conto fornitori + contanti (v4.43–4.45), assegni (v4.49) | ✅ |
| — | PDF delle fatture estere allegati alle autofatture TD16–19 (v4.57.0–4.57.1) | ✅ |
| — | Scheda ISA: rilevazione dati per lo studio, un PDF per hotel (v4.60.0) | ✅ |
| — | Estratti conto carte (Amex, BCC, TASCA): passo 1 lettura+import ✅ v4.46.0 · passo 2 attribuzione ai fornitori ✅ v4.47.0 · passo 3 schermate ✅ v4.48.0 | ✅ |

**Carte — stato (05/12/2026)**: completato (v4.46–4.48). I 24 PDF 2026 sono importati (manca l'Amex del 06/01/2026;
BCC di dicembre e Amex del 06/12 da caricare quando arrivano, da "Import e saldi"). Nomi in carta impostati: Google
Ads, Facebook (2 nomi) → Meta, Brico Center → Sogefer, Rimini HFB Eco → Ikea, Tigotà → Gottardo, MailUp → TeamSystem,
ZanHotel → Hotel Gross. Esito: 190 fatture `pagata_carta`, estratti Google 0,00 e Meta 0,08. **Da fare dall'utente**:
smaltire le ~21 spese in Fornitori → «Spese con carta da assegnare» (Amazon 2×1.000, Deghi, CC Misano TASCA 392 €,
Sklum, Metro.de…).

**Fase 4 — quando riprendere** (al 08/12/2026: C 52 abbinamenti su 30 fornitori, D 2 previsioni salvate 05/11 e 02/12):
- C quando ≥ ~60 abbinamenti automatici/confermati su ≥ 10 fornitori:
  `SELECT count(*), count(DISTINCT codice_fornitore) FROM tesoreria_abbinamenti WHERE stato IN ('automatico','confermato')`.
  Base già pronta: abbinamenti + `tempi_pagamento()`. Il file Passcom delle rate **pagate** (stato P) **non serve**: la sua
  "data pagamento" è la chiusura contabile della partita, non il pagamento.
- D quando ≥ 3 previsioni salvate distanti ≥ 1 mese con mesi già chiusi (`tesoreria_previsioni_salvate`).

## Banca chiusa nella classica (v4.69.0, 26/12/2026)
- **Conti e fidi, saldi a mano, categorie, regole, ricalcolo, soglie degli avvisi, categoria e note dei movimenti si
  modificano solo in HotelOS v5**: qui rispondono **410** con il rimando (`chiuso_in_v5()` e
  `chiudi_rotte()` in `tesoreria_shared.py`, elenco dei percorsi in fondo a `tesoreria_config.py`); le pagine sono in sola lettura con `AvvisoV5` (`helpers.jsx`).
- Restano aperti: `PUT /movimenti/{id}` con il solo `{"straordinario"}` (Admin → Spese straordinarie), «Non sono suoi» nei
  Fornitori (categoria a mano con `cambia_categoria()`), il fornitore nel dettaglio di un movimento, tutti gli import e
  «Rileggi i file originali» (che ricalcola con le regole scritte in v5: stessa tabella).
- Nei test i dati di queste parti si scrivono direttamente (`_salva_saldo`, `_categoria_a_mano`, `_ricalcola`).

## Scadenzario e Fatture chiusi nella classica (v4.70.0, 26/12/2026)
- **Abbinamenti (conferma, scarto, annulla, a mano, ricalcolo), pagate a mano, fornitori pagati con carta e PDF delle
  fatture estere si modificano solo in HotelOS v5**: qui 410 (`chiudi_rotte()` in `tesoreria_shared.py`, usata in fondo a
  `tesoreria_abbinamenti.py` e `tesoreria_fatture_pdf.py`). Pagine in sola lettura; i PDF si aprono anche qui.
- Restano aperti: «Pagata in contanti» (Fornitori e dettaglio del fornitore nello Scadenzario), «Assegna a spesa
  straordinaria» dalle Fatture, import di Passcom, ZIP AdE, banca e carte. `ricalcola_abbinamenti()` parte ancora dopo ogni
  import e rispetta le scelte fatte in v5 (stesse tabelle).
- Le regole degli abbinamenti e dei PDF esteri scritte sotto valgono ancora; i comandi citati sono in v5.

## Mappa del codice
- Modelli `app/models/tesoreria.py`; migrazioni `tes001_2026` … `tes032_2026`.
- Router aggregatore `routers/tesoreria.py` (prefix `/tesoreria`) + `tesoreria_shared.py` (permessi `puo_vedere`/
  `puo_modificare`/`puo_importare` = `richiedi_permesso('tesoreria', …)`, `storage_dir()` da env `TESORERIA_DIR`,
  `regole_attive()`, `categoria_automatica()`, `ricalcola_categorie()`, `aggiorna_caparre()`, `indice_welcome()`,
  `cella_importo()`/`cella_data()` per gli export). Sotto-router: `_import`, `_movimenti`, `_config`, `_report`, `_kpi`,
  `_scadenzario`, `_scadenzario_report`, `_abbinamenti`, `_impegni`, `_impegni_abbina`, `_piani`, `_previsione`,
  `_caparre`, `_fatture`, `_fatture_pdf`, `_fatture_stato`, `_iva`, `_documenti`, `_fornitori`, `_contanti`, `_carte`, `_carte_fornitori`, `_isa`.
- ⚠️ **Copia in HotelOS v5**: `services/tesoreria_caparre.py`, `aggiorna_caparre()` e `indice_welcome()` sono copiati
  in v5 (`app/modules/tesoreria/caparre.py`), che li chiama dopo l'import Welcome (passato a v5 il 24/12/2026):
  **modificare entrambe**; in v5 `test_caparre_uguali_alla_classica` confronta le funzioni con questo progetto.
- Servizi puri `services/tesoreria_*.py`: `parser` (CBI), `classificatore`, `saldi`, `report`, `passcom_parser`,
  `scadenzario`, `abbinamento`, `calendario`, `tari_parser`, `piani`, `previsione`, `caparre`, `fatture_parser`,
  `fatture`, `fatture_vista`, `fatture_pdf`, `iva`, `spese_straordinarie`, `documenti_parser`, `estratto`, `carte_parser`, `carte_attribuzione`, `isa`.
- Frontend `pages/Tesoreria.jsx` (tab in `localStorage('tesoreria_tab')`, `?tab=`), `pages/tesoreria/Tab*.jsx`
  (Posizione, Consuntivo, Movimenti, Scadenzario, Fornitori, Fatture, Previsione, Impegni, Caparre, KPI, Import,
  DocumentiFiscali), `helpers.jsx` (`permessiTesoreria()`, `Importo`, `BadgeCategoria`, `SelectCategoria`,
  `AvvisoV5`, `STRUTTURE`, `causaleDi()`, `intervalloAnno`/`annoDi`/`etichettaAnno`/`periodoAnno`),
  `VistaFattura.jsx`, `CardIva.jsx`, `ImportFatture.jsx`, `ImportPdfEsteri.jsx`, `ModaleContanti.jsx`, `UsciteContanti.jsx`;
  Admin `pages/admin/AdminTesoreria.jsx` (conti, categorie, regole e soglie in sola lettura; affitti, mutuo, ricorrenti, spese
  straordinarie, compensi, advertising, previsione, fiscale; `InputDataSalvata`).
- File su disco in `uploads/tesoreria/` (= `HOTELOS_UPLOADS_DIR/tesoreria`, ACL per l'utente `hotelos`, senza → PermissionError);
  nel DB `percorso` **relativo a `storage_dir()`**: scrivere con `da_salvare()`, leggere con `file_salvato()`/`esiste_file()`
  (`tesoreria_shared.py`), mai `Path(percorso)` diretto. Cartelle: `banca/{anno}/`,
  `scadenzario/{anno}/`, `fatture/{anno}/` (ZIP originali), `fatture_estere/{anno}/` (PDF dei fornitori esteri), `carte/{anno}/` (PDF carte), `documenti_fiscali/`, `_anteprima/{token}/` (24 h).
- Permessi: default solo admin, configurabile per ruolo/utente (`app/permessi.py`, condiviso con `lista_moduli()`).
  La sessione dell'app ha `autoflush=False` (i test no): `db.flush()` prima di funzioni che rileggono ciò che si è
  appena aggiunto (es. `sincronizza_piani()`).
- Test: `tests/test_tesoreria_*.py`, fixture finte in `tests/fixtures/tesoreria/`.

## Scheda "Import e saldi" (`?tab=import`, v4.58.0)
- Quattro sezioni per fonte (`SegmentedControl`, `localStorage('tesoreria_import_sez')`, `?sez=` dai link delle
  Attività, tolto dopo l'uso): **Banca** (estratti XML CBI + storico), **Carte** (estratti PDF + saldi carte e
  prepagate), **Fatture** (ZIP AdE + PDF esteri), **Passcom** (scadenzario fornitori).
- In cima la **riga di stato** (`GET /tesoreria/import-stato`, `tesoreria_import_stato.py`): per banca, amex, bcc,
  tasca, fatture_ade, pdf_esteri, passcom lo stato dell'attività ricorrente (da `routers/attivita._con_ritardi`, mai
  ricalcolato) e l'ultimo dato caricato; clic = apre la sezione. Attività spenta in Admin = voce assente.
- Storici ridotti agli ultimi 5 (carte 6, saldi 8) con «Mostra tutti» (`useRidotto()` in `helpers.jsx`); istruzioni
  AdE aperte solo finché non c'è uno ZIP (poi vale la scelta salvata).
- Nuovo import nella scheda → sezione giusta, voce in `VOCI` di `tesoreria_import_stato.py`, link `&sez=` in `CATALOGO`.

## Conti, estratti conto, classificazione (Fase 1)
- Conti: principale 095081, POS 217746 (fido 130.000 €, scadenza 30/09/2027), carte AMEX e BCC, prepagata TASCA, conti
  `cassa`. Nessuna cancellazione, solo `attivo`. IBAN obbligatorio se `ha_import`.
- **Import solo XML CBI** (`CBIBdyBkToCstmrStmtReq`), conto dall'IBAN, saldi `OPBD`/`CLBD` per giorno, antiduplicato
  `impronta` = `R:{AcctSvcrRef}` (stabile tra esportazioni) o `H:{sha256}`. Errori bloccanti: IBAN multiplo, stato ≠
  BOOK, giorno che non quadra, saldi non continui, riferimenti ripetuti. ElementTree: `findall('.//{*}…')`, non `iter()`.
- Anteprima/conferma (`/import/anteprima|conferma`, 409 stesso file). Saldi del file vincono su un saldo manuale.
  Eliminazione `?conferma=true`: toglie i movimenti che quell'import ha inserito **per primo** (quelli trovati già
  presenti da un import successivo spariscono: ricaricarlo).
- Dopo conferma/eliminazione di un estratto: `ricalcola_abbinamenti()`, `abbina_impegni()`, `aggiorna_caparre()`,
  `salva_automatica()` della previsione (dopo il commit: un errore non annulla l'import).
- **Controparte e causale** da dati strutturati (`controparte_e_causale()`): campi etichettati del testo + `RltdPties/*/Nm`
  a colonne fisse per codice ABI (bonifici/giroconti/stipendi nome nei primi 24 car.; SDD; Ri.Ba.; esteri ORD/BEN;
  istantanei "BEN"). `descrizione` = testo completo (usato da regole e ricerca), `causale` = solo causale.
  "Rileggi i file originali" (`POST /import/riprocessa`) rilegge gli XML conservati: niente reimport.
  Ri.Ba. senza `Nm` (file "movimenti 8081 20-10 02-11.xml", unico così): nome dalla descrizione dopo «Addebito RIBA CBI
  attivo <rif> <gg/mm/aa>», 24 caratteri come con `Nm` (v4.49.2; corrette le 32 Ri.Ba. del 02/11/2026). Gli SDD senza
  `Nm` restano senza nome (nella descrizione gli spazi sono compressi: le colonne non tornano) → assegnare a mano.
- **Regole**: campo descrizione|controparte, operatore inizia|contiene, valori OR + `valori_anche` AND, segno, priorità.
  Sul nome usare `inizia` sulla **controparte** (la banca attacca la causale al nome). ⚠️ Giroconti: mai "contiene KM DI
  MARE" sulla descrizione (ogni bonifico in uscita ha "Intestazione ordinante: KM DI MARE SRL").
  Categoria manuale mai toccata dal ricalcolo; categoria disattivata = sue regole ignorate; `da_classificare` protetta.
  Categoria «Restituzioni a clienti» (tes028, v4.52.0): uscite con "RESTITU"/"RISTITU" e (tes031, v4.55.1) "STORNO
  CONTO"/"PARTENZA ANT"/"ARRIVO POSTICIP" nella descrizione ("RIMBORSO" da solo no: anche fornitori), priorità 85
  (prima di tassa di soggiorno, affitti, OTA); nella previsione nel gruppo «altre» (~15.000 €/anno, prima erano tra
  i fornitori). 80 movimenti riclassificati il 06/12/2026 (26.941,67 €).
  Storni bancari nella categoria del movimento che annullano. Assicurazioni = "MANCINI ASSICURAZIONI DI MANCINI ANDREA";
  Arturo Mancini Srl è un fornitore di merce (tolto dalla regola 21 sul DB reale, il seme `tes001` lo contiene ancora).
- `straordinario` sul movimento = spesa una tantum: resta nel consuntivo, esce dalle stime della previsione.

## Posizione, consuntivo, KPI
- `GET /posizione?giorno=`: saldo banche (`saldo_a_data()`), contanti (Cassa di Corrispettivi via `riepilogo_cassa()` +
  conti cassa), prepagate, carte da addebitare, liquidità netta, fido (conteggiato fino al giorno di scadenza compreso;
  scaduto → fuori + avviso rosso, arancione 60 gg prima), caparre future. Avvisi da `app_config['tesoreria_soglie_avvisi']`
  (`giorni_estratto` 7, `giorni_saldo_carta` 35, `giorni_preavviso_fido` 60): età estratto = `created_at` dell'ultimo
  import (il conto POS fuori stagione non ha movimenti), discrepanze saldi, carte, cedolini mancanti, da classificare.
- **Carte di credito**: si inserisce solo il totale di ogni estratto (AMEX chiusura il 6, BCC il 28) come saldo manuale;
  vale finché in banca non compare un'uscita di pari importo dopo la chiusura entro 45 gg con `testo_addebito` nella
  descrizione, poi zero (`stato_carta()`). **TASCA**: saldo dalla «Disponibilità» del PDF importato (v4.50.0), a mano
  solo nei mesi senza lista; le ricariche non si sommano.
- `GET /consuntivo`: entrate/uscite/netto **operativo** (escluse le categorie `escludi_da_operativo`: giroconti,
  erogazione mutuo; le rate del mutuo sono operative), con tutti i conti giroconti esclusi, quadratura, confronto anno
  prima (`anno_prima()`, 29/02→28/02; `ap_completo`). Export xlsx/csv/pdf (pdf A4 orizzontale con `larghezze_pdf`).
- `GET /kpi?anno=&tipo_anno=`: andamento saldo (anno prima con colore diverso, tratteggiato: eccezione voluta a
  `STILE_CONFRONTO`), punto più basso e uso fido, mesi di autonomia (dalla previsione realista; vecchia stima in nota),
  costo incassi (commissioni ABI `16//60`, `16//63`), peso uscite su incassi, tassa di soggiorno per trimestre
  (incassata da `report_fatturati()`, annullati esclusi; un versamento vale per il trimestre **prima** del bonifico;
  lo "scarto" incassato − versato non è un debito), fornitori (debito, scaduto, da segnalare, tempi, top 10).
- **Anno solare / alberghiero** (toggle in cima, default solare): alberghiero = 1/10–30/9, chiamato con l'anno di fine
  (2026 = "2025/26"). Funzioni uniche `intervallo_anno()`, `anno_di()`, `etichetta_anno()` in `services/tesoreria_report.py`.

## Scadenzario Passcom e abbinamento (Fase 2)
- File: SpreadsheetML windows-1252, foglio `-Scaddoc`, colonne via `ss:Index`, importi con **punto**, riga `Totale` =
  somma. Si carica **solo il "da pagare"** (file delle pagate rifiutato). Righe `*PAREGGIO*` = pagamenti registrati
  dallo studio a una data diversa dalle fatture; righe di sola colonna 4 = frammenti di ragione sociale (ignorate).
  `chiave` = conto+protocollo+scadenza+importo (`#n` per righe identiche).
- **Passcom lavora per anno contabile** (= anno dell'ultima registrazione): import a fotografie per data; una
  fotografia può essere fatta di più file (anni contabili diversi, a cavallo d'anno). Stesso giorno e stesso anno
  contabile → sostituzione previa conferma. `fotografia_corrente()` = per anno contabile l'import più recente, uniti.
- **Pareggi e note di credito** (`compensa_pareggi()`): ogni nota di credito riduce le fatture dello **stesso stato**
  (aperte/pagate), prima stessa scadenza; poi il credito dei pareggi copre **prima le scadenze già pagate** (in banca o
  a mano: lo studio le ha registrate come pareggio → non da segnalare), poi le aperte dalla più vecchia. Residui prima
  del 1/1 dell'anno precedente in un riquadro a parte.
- Stati riga: pareggio, pagata_banca, pagata_manuale (anche contanti), pagata_carta, da_confermare, residuo, scaduta,
  aperta, compensata. Totali sulle quote `aperto`/`da_segnalare`. "Da segnalare" = pagata in banca ma aperta per lo
  studio (export per lo studio).
- **Importo dovuto** (`importo_dovuto()`): se la fattura elettronica collegata ha **una sola** scadenza Passcom e le sue
  rate sommano **meno** dell'importo Passcom, vale la fattura (mai per alzare, mai note/autofatture); senza rate =
  totale − ritenuta; omaggio "senza rivalsa / nulla è dovuto" nella causale → zero. Differenza = `non_dovuto`, da
  segnalare. Calcolato prima di `compensa_pareggi()`.
- **Abbinamento** (`abbina()`, puro): canali per codice ABI — Ri.Ba. `31//48` (±3 gg, gruppo fornitore+data, somme),
  SDD `31//22`/`31//21` (±7), bonifico `26//11`/`26//10`/`26//31` (±15, anche somme con numero fattura citato;
  oltre, solo se importo, nome e numero fattura citato coincidono e il pagamento è uno solo: sempre proposto),
  assegno `13//00` (sempre proposto). La modalità di Passcom è indicativa: altri canali −30/+45 gg, sempre proposti.
  **Importi 1:1 al centesimo**; ±0,01 solo sulle somme. Automatico solo con modalità indicata + nome forte + un solo
  candidato. `forza_nome()` 2/1/0: 1 richiede che **tutte** le parole del nome in banca siano nel nome del fornitore.
  Ogni parola conta una volta da entrambe le parti (v4.51.3: 'STEFANO DI STEFANO' prendeva la caparra resa a un
  'STEFAN'); se l'unica parola in comune è generica (`PAROLE_GENERICHE`: ITALIA/ITALY, EUROPE, SERVICE, HOTEL…)
  serve anche una sigla corta uguale ('DM' di DM EUROPE) o tutto il nome in banca nel fornitore (ETS … UCM Italy ≠ HP
  Italy). Cambiati solo 6 pagamenti degli estratti, nessun abbinamento né spesa con carta.
  `parole()`: maiuscolo, senza accenti, sigle unite, forme societarie tolte (`_chiudi_sigla()`), memorizzata.
  Alias imparati alla conferma (`tesoreria_fornitori_banca`), P.IVA ↔ codice Passcom (`tesoreria_fornitori_piva`).
  Pagate a mano persistono per chiave tra le fotografie; coppie scartate non riproposte.
- **Fornitori pagati con carta** (`app_config['tesoreria_fornitori_carta']`, oggi Google Ireland, Meta): stato
  `pagata_carta`, fuori da da-pagare, da-segnalare, abbinamenti e previsione.

## Fatture elettroniche passive (Fase 5)
- Fonte: ZIP dal portale AdE "Fatture e Corrispettivi" (istruzioni fisse nella sezione di upload): richiesta Puntuale,
  **Ricevute**, tipo Tutte, **data di ricezione** (mai emissione), un mese intero dopo la sua fine (massimo un
  trimestre per richiesta; limite di richieste al giorno). Storico caricato 01/01/2025 → 29/10/2026 (8 ZIP, 4.707).
- **Fatture fuori dagli ZIP AdE** (v4.55.4): le parcelle intestate al **solo codice fiscale** dell'azienda (senza
  `IdFiscaleIVA` del cliente, es. notaio Dario Nardi 2026) non arrivano nello ZIP del portale. Si caricano una per una
  (.xml / .xml.p7m dal gestionale GoProfit/PassGo) nella stessa DropZone: `come_zip()` le mette in uno ZIP, niente
  metaDato (impronta per hash, nessuna data di ricezione); se poi arrivano anche in uno ZIP AdE la doppia è riconosciuta
  per P.IVA + numero + data. Cliente = `IdFiscaleIVA/IdCodice` oppure `CodiceFiscale`.
- Lettore `parse_zip_fatture()`: `.p7m` con `openssl cms -verify -noverify -nosigs -inform DER` (anche base64), ZIP
  annidati, BOM, file con prefisso `{idfile}_`; errori per file senza bloccare; rifiuto di fatture emesse dall'azienda
  o intestate ad altri. **Dedup per `idfile` SDI**, mai filtrare per data (i confini tra richieste si sovrappongono).
  XML salvato **senza Allegati**; PDF del fornitore riletto dallo ZIP conservato (`trova_nel_zip()`), in linea solo PDF
  e immagini (il resto `attachment` + `nosniff`: l'HTML di un fornitore verrebbe eseguito).
- **Da pagare = Σ rate (`ImportoPagamento`)**, altrimenti totale − ritenuta; Amazon arrotonda (usare il totale).
- **Numero in Passcom = ultime 6 cifre senza zeri iniziali** (`numero_passcom()`); fattura nello scadenzario = stesso
  numero + stessa data + nome compatibile o P.IVA già nota.
- Stati (`stato_fatture()`): autofattura (TD16–19 …) · in_scadenzario · pagata_banca · pagata_manuale · pagata_carta ·
  da_confermare · **da_registrare** (ricevuta ≥ ultima registrazione dello studio − 15 gg) · chiusa. Nessuno stato "da
  verificare" (scelta dell'utente: rischio accettato). Le rate non in Passcom ricevute di recente entrano negli
  abbinamenti con chiave `XML:{impronta}#{rata}` (stessi endpoint dello scadenzario per pagare/abbinare a mano);
  senza scadenza: data + giorni abituali del fornitore (mediana) o 30; senza modalità → finestra larga, da confermare.
- **Stima IVA mensile** (`/tesoreria/iva`): vendite = IVA da `report_fatturati()` (caparre CP ed ES fuori), acquisti =
  imposta SDI per **mese di ricezione** (note in meno, autofatture escluse); versamento il 16 del mese dopo se > 25,82 €;
  gennaio riparte da zero. Solo mesi **completi** generano impegni `iva:{anno}-{mm}`; mesi futuri: agosto = ultimo agosto
  versato, gli altri a credito. Sottostima ~9% degli acquisti con IVA fuori dallo SDI → tende a sovrastimare il dovuto.
- Attività ricorrente `fatture_ade` automatica (import fino a fine mese −3 gg).
- **PDF delle fatture estere** (v4.57.0, `tesoreria_fatture_pdf`): per gli acquisti esteri lo SDI ha solo l'autofattura
  dello studio (TD16–19, senza allegati; **TD16 compresa**: lo studio la usa anche per Meta, Maisons du Monde e i
  venditori Amazon). Il PDF originale (Google, Meta, Canva, OpenAI…, su Drive) si carica in
  "Import e saldi" (PDF singoli o ZIP della cartella di Drive, anche misti; non-PDF ignorati, doppioni per sha256) o
  dalla scheda dell'autofattura («Allega PDF»). Abbinamento `abbina()` (`services/tesoreria_fatture_pdf.py`) sulle
  `fatture_collegate` dell'autofattura, dove lo studio scrive solo le **ultime cifre** (Google 5738066300 → "66300",
  Meta = fine dell'ID transazione, OpenAI "D9641757 0031" → "70031" con un **carattere nullo** al posto dello spazio
  nel PDF, venditori Amazon IT60006GNB0OHI → "6GNB0OHI" con lettere): data collegata tra le date del PDF + ultimo
  gruppo alfanumerico (≥ 3, con una cifra) in coda a un codice del PDF (gruppi di cifre separati da spazio/nullo/
  trattino anche riuniti); oppure numero ≥ 5 cifre + imponibile tra gli importi del PDF. Più candidate → vince l'unica con
  l'imponibile, se no a mano. Mai solo per importo (OpenAI in dollari). Un'autofattura che ha già un PDF non è
  candidata in automatico. I non abbinati restano 24 h in `_anteprima/pdf_{token}` per la scelta a mano. In
  «Vedi fattura» il PDF estero è la vista predefinita. Eliminare l'import ZIP AdE cancella anche i PDF collegati (righe).
  Sotto il caricamento (v4.61.0): **storico dei PDF caricati** (`GET /fatture/pdf-esteri/storico`, ultimi 5 + «Mostra
  tutti», «Vedi» apre l'autofattura) e **autofatture ancora senza PDF** (da `/autofatture`, `ha_pdf` falso, filtro per
  fornitore): servono a scegliere quali file prendere dalla cartella del commercialista.
  Attività mensile `pdf_esteri` il 15. Primo carico 2026 (08/12/2026): 121 abbinati + 12 dopo la v4.57.1; i nomi dei
  file su Drive a volte hanno anno o giorno/mese sbagliati (Booking scrive 2026-03-07 per il 3 luglio): non usarli.

## Previsione (Fasi 3–4)
- **Impegni** (`tesoreria_impegni`, `codice` stabile): generando di nuovo si aggiornano solo stima e base, mai
  `importo_confermato`, `data_manuale`, pagati, manuali. Fonti: calendario fiscale (`genera_impegni()`), piani
  (`sincronizza_piani()`: affitti, mutuo, ricorrenti, spese straordinarie, compensi, advertising), voci a mano.
  Abbinamento alla banca `abbina_impegni()` (automatico solo con importo esatto; un addebito F24 chiude più deleghe).
- **Calendario fiscale** (non dipende dallo studio): date per legge con slittamento (`scadenza_legale()`, festivi,
  proroga 1–20 agosto); importi in `app_config['tesoreria_fiscale_parametri']` (Admin `tes-fiscale`). Regole:
  - IVA **mensile** (non trimestrale); in pratica a debito solo **agosto** (versata il 16/9); niente acconto di dicembre.
  - **Credito IVA annuale strutturale** (vendite 10%, acquisti 22%): `simula_credito()` lo consuma sugli F24 in ordine
    di scadenza, **TARI esclusa**; oltre 5.000 € solo dopo la dichiarazione. Righe `crediti_iva` con `disponibile_dal`;
    il residuo lo aggiorna l'utente ogni mese (attività `credito_iva`, date in `credito_iva_aggiornamenti` scritte solo
    dal backend). Niente import delle quietanze nei dati (decisione dell'utente). Stima credito 2026 = 24.000 €.
  - Altri crediti F24 (1701, 1704, 1631, 1627…) stimati dallo stesso mese dell'anno prima (`coperto_altri`), scalati
    prima del credito IVA. `senza_credito` sull'impegno = F24 pagato senza usare il credito IVA (passa ai successivi).
  - F24 dipendenti il **16 del mese dopo** (da `costi_f24_per_mese()` dei cedolini). IRES/IRAP: acconti **50/50 storico
    100%** (ISA, 1° acconto al 20/7, 2° al 30/11, saldo col 1°); nessun concordato dal 2026 → IRES stimata dall'utile
    contabile (`risultato_per_mese()`), grezza fino alla dichiarazione. Tassa di soggiorno il 15 del mese dopo il trimestre.
  - TARI (la paga la S.r.l.): acconto **75%** del totale dell'anno prima a fine giugno, conguaglio al **1° dicembre**;
    con l'avviso (PDF della PEC letto con pdfplumber, o a mano se scansione) importi veri. IMU no.
  - Fisse: libri sociali 7085 (16/3), diritto camerale 3850 (luglio), INAIL 4 rate, registro contratto ERICE 1550 (gennaio).
    1040 a mano; 1075/4731 e F23/ravvedimenti fuori.
- **Affitti** (Admin `tes-affitti`): ogni rata = data + **importo fisso in euro** (`importo`, la % si ricava dal canone e
  non cambia l'importo se cambia il canone; un canone sotto le rate in euro è rifiutato) **oppure % del canone**
  dell'anno di competenza; «A saldo» (`automatica: true` in inserimento) = rata che chiude il 100%. Campi € e %
  accettano "15.000", "15.000,00", "€", "%" (`_numero_digitato`: negli euro il punto è il separatore delle migliaia). Sotto il 100% la
  differenza è "da pianificare" (fuori previsione); con ≥ 2 rate l'ultima chiude il 100%, salvo `percentuale_fissa`
  (% o importo scritti a mano dopo l'inserimento, rate in euro sempre: resta quella, il resto è da pianificare; `PUT {automatica: true}` = pulsante
  "Rendi automatica"; la somma non supera mai il 100%); % oltre 100 rifiutata
  con messaggio (anche sull'ultima rata, che salva comunque il valore: un importo in euro superava `Numeric(9, 6)` → 500). Abbinamento su `nomi_banca`.
  Canoni IVA inclusa: Du Parc 158.600 (parte correlata, nessun contratto vincolante: date decise dall'utente in base
  alla liquidità, fattura a fine anno, rate da dicembre a luglio; ex S.A.S. ora S.N.C.), Club Hotel 176.900 (ERICE SNC,
  dal 1/1/2026, 30/11 anno prima + 30/4 + 31/8), International 183.000 (3 × 61.000 al 1/1, 1/7, 1/8, fino al 2029).
  Il riaddebito Du Parc 53.304,36 € del 13/07/2026 è una tantum (rimborso dell'affitto Club 2025 pagato dal conto
  sbagliato).
- **Mutuo**: piano `.xls` BIFF letto con `xlrd`, importo rata + 1,50 € di spese, tasso variabile (ricaricare il piano:
  le rate pagate restano).
- **Ricorrenti** fuori scadenzario (assicurazioni Unipol/Mancini, RAI, BCC Assicurazioni; dal 08/12/2026 contributo
  associativo ETS in 4 rate apr/lug/ago/ott, canone insegne STEP a febbraio, canone pubblicità Comune di Gabicce a
  ottobre, importi 2026): sottratti dalla stima della loro categoria. SIAE non è ricorrente (pagata con Amex a fine
  giugno, nella stima «Carte»). VVF (pagoPA Ministero dell'Interno) non ricorrente per scelta dell'utente.
- **Spese straordinarie** (tabella interventi, Admin `tes-interventi`): per **anno alberghiero**, importo stimato + rate
  (data + %, l'ultima chiude il 100%), gruppo `interventi` della previsione. Collegabili fatture Passcom, fatture SDI
  (anche chiuse; estere TD16–19 all'imponibile, modalità e data a mano) e pagamenti in banca (segnati `straordinario`).
  **Mai contato due volte**: `coperto_intervento()` non somma i pagamenti che pagano una fattura collegata; le fatture
  pagate collegate si tolgono dallo storico (`da_togliere()`/`applica_allo_storico()`, per modalità e mese); pagamento
  cercato anche per importo uguale ±90 gg (`abbina_per_importo()`).
- **Compensi soci** (marchio/amministratori, netti, decisi ogni anno, nessuna stima) e **Advertising** Google/Meta
  (sempre AMEX, piano per anno alberghiero in €, impegno all'addebito carta del mese dopo, mai abbinato alla banca;
  la stima «Carte» lo sottrae).
- **Motore** (`services/tesoreria_previsione.py`, calcolato a ogni richiesta, orizzonte fino a fine 2027 poi 12–15 mesi):
  - Entrate = entrate in banca dello stesso mese dell'anno di riferimento × `fattore_budget()` (Budget ÷ ricavi
    dell'anno di riferimento, hotel + ristoranti IVA inclusa; ricavi 2025 da `lordo_storico_anno()` WAVE × 1,10).
    Il 2025 non è affidabile per il ritmo degli incassi.
  - Uscite stimate = media pesata degli ultimi ≤ 2 **anni solari interi** (`PESI_ANNI` 2:1), stessi anni per tutti i
    mesi, senza straordinari, × crescita per gruppo (Admin `tes-previsione`); a nov–dic l'anno in corso conta già,
    completato con la previsione stessa (`completa_anno_corrente()`). Escluse le categorie coperte da impegni (affitti,
    F24, tassa, mutuo, assicurazioni) e sottratti scadenzario, ricorrenti, estratti carta, già avvenuto nel mese.
  - Scenari pessimista (−10% incassi, +5% uscite) / realista / ottimista (+5% incassi). Fido solo fino a scadenza.
  - **Caparre** (fonte banca, causale dei bonifici da clienti; `leggi_arrivo()`, incrocio per nome con le prenotazioni
    Welcome non disdette `abbina_prenotazione()`, stati manuali `senza_periodo`/`escluso`): `rettifica_caparre()` =
    caparre in banca oggi − anno prima alla stessa data × fattore, sul mese di arrivo. Caparre con carta invisibili.
  - **Stipendi netti** dai cedolini (`netti_per_mese()`) al **10 del mese dopo** (`GIORNO_STIPENDI`), pagati se il
    personale in banca arriva al 90%; avviso cedolini mancanti dopo il 5.
  - Fatture da registrare (SDI) come uscite certe per modalità.
  - Spese ordinarie/straordinarie: `straordinarie` e `saldo_ordinario` per riga; nel grafico linea verde che riparte
    da zero ogni anno con scalino a fine anno (calcolo nel frontend `datiGrafico()`).
- Prova senza scrivere `POST /previsione/prova` (sposta rate Du Parc, accende/spegne spese). Salvataggio `POST
  /previsione/salva` e **automatico** al primo estratto del mese che arriva a fine mese prima (−4 gg); avviso dal giorno 8.

## Scheda ISA (`?tab=isa`, v4.60.0)
Rilevazione dati che lo studio chiede a fine stagione per gli ISA (ex studi di settore, alberghi), dal modulo
«Rilevazione-dati-anno … -ISA.docx». **Un modulo per hotel (DPH, CLB, INT), solo albergo**: Mare Mosso e Buona Onda fuori.
- Valori calcolati (mai salvati): camere = `hotel_seasons.total_rooms`; posti letto = Σ `rooms.posti_letto` attive
  (confermati dall'utente come dati di licenza); presenze = Σ pax Revenue (`_carica_righe()`) nella stagione; giorni di
  apertura = apertura → chiusura **compresa**; giorni senza presenze = pax 0 (giorni senza riga Revenue → avviso, non
  contati); tassa di soggiorno = versamenti in banca categoria `tassa_soggiorno` **per competenza della stagione**
  (finestra 1/4 → 31/3 dell'anno dopo), struttura dalla causale (`struttura_da_causale()`: du parc / club /
  international) o scelta a mano (`tesoreria_isa_versamenti`, NULL = altra stagione); tassa incassata da
  `report_fatturati()` solo come confronto.
- Vendite in **percentuale** (il modulo vuole % oppure importo), somma 100 con i resti maggiori: prenotazioni Welcome
  non cancellate con arrivo nell'anno (`_applica_filtri()`), importo − «Totale tassa soggiorno» di `dati_grezzi`, per
  `canale_vendita`. Gruppi (decisi l'11/12/2026): **diretta** = Mr Preno, Booking Engine, Walk-In, Convenzionato;
  **intermediata** = Booking.com, Italcamel, Riprotezione altro hotel; vuoto per pieno e allotment nessuno. Mappa in
  `app_config['tesoreria_isa_canali']` (chiave `chiave_canale()`, modificabile dalla scheda), canale nuovo = da
  classificare, fuori dalle percentuali con avviso.
- Solo a mano: presenze gratuite, presenze bambini con sconto ≥ 50% (indicazioni dello studio: 30% e 40% non contano;
  2 bambini × 7 notti = 14 presenze), presenze ISTAT tavola A (solo confronto, avviso oltre ±1%: lo studio vuole l'ISTAT).
- Valore a mano su voce calcolata = correzione (viola), tabella `tesoreria_isa_valori` (UNIQUE anno+struttura+voce).
- Anagrafica del dichiarante: Admin → Cash Flow → Dati ISA (`app_config['tesoreria_isa_anagrafica']`, fuori da git).
- `GET /tesoreria/isa?anno=&struttura=`, `PUT /isa/valore`, `PUT /isa/versamenti/{movimento_id}`, `PUT /isa/canali`,
  `GET|PUT /isa/anagrafica`, `GET /isa/pdf` (reportlab, stessa impostazione del .docx). Attività annuale `isa` (30/11).

## Documenti fiscali PDF (`?tab=documenti`)
- Caricati da HotelOS, letti nel backend con pdfplumber (**nessuna API esterna**: dati fiscali non escono dal server).
  IVA → VL33, Redditi SC → RN17 (un PDF per quadro), IRAP → IR21, TARI → lettore avviso, quietanze F24/F23 → **solo
  archivio**. Doppioni per `firma` (sha256 del testo senza la riga "Data … Ore"). Soggetto diverso → da verificare.
- Da verificare → skill `/documenti-fiscali` (Claude legge e propone, `imposta_lettura()`); **la conferma è sempre
  dell'utente in HotelOS**. Conferma = dati in `tesoreria_fiscale_parametri`, rigenera impegni, spunta attività, archivia.

## Estratti conto fornitori e contanti (scheda Fornitori)
- Fornitore = P.IVA delle fatture SDI; ricostruito da **fatture SDI + banca + Cassa** (Passcom solo come controllo).
  Fattura in Avere; pagamenti, note di credito, quote non dovute in Dare; rimborsi del fornitore in Avere solo se la
  causale lo dice. Formato Data · Descrizione · Dare · Avere · Saldo · Note; codice conto 601.xxxxx.
- Elenco fornitori, filtri (solo frontend, `FILTRO_SALDO` in `TabFornitori.jsx`, soglia 0,01 €): Tutti · Con saldo
  (≠ 0) · Con saldo avere (> 0, da pagare) · Con saldo dare (< 0, pagato in anticipo) · Con note.
- **Modalità Check (v4.53.0)** nell'estratto (interruttore, preferenza in `localStorage('tesoreria_estratto_check')`):
  barrate le righe dall'apertura che si pareggiano, `pareggi(righe, certi)` in `tesoreria_estratto.py` (pura, solo
  calcolo): 1) collegamenti certi (`collegamenti_certi()`: abbinamento con scadenze Passcom/rate XML, carta, contanti,
  pagata a mano); 2) numero della fattura citato nella causale, anche a rate; 3) stesso importo, il più vicino;
  4) somme fino a 4 righe tra le 10 più vicine (Ri.Ba. per più fatture, fattura in rate), le più vecchie. Ritenute e
  non dovuto si barrano con la loro fattura. Spunta a mano salvata in `tesoreria_estratto_check` (piva, chiave,
  barrata True/False; `PUT /fornitori/{piva}/check`, `null` = torna all'automatico). Riquadro «Da mettere a posto» =
  righe non barrate e somma (= saldo se le barrature a mano sono in pari); «Nascondi le barrate». Al 06/12/2026: 114
  fornitori su 184 tutti barrati; MARR no (più Ri.Ba. lo stesso giorno per decine di fatture: serve lo scadenzario).
- Estratto di un fornitore: «←» torna all'elenco com'era (ricerca, filtro, ordinamento, sezioni aperte, posizione
  nella pagina: stato `vista` tenuto in `TabFornitori`), «Tutti i fornitori» lo riapre senza ricerca né filtri.
- **Apertura** `app_config.tesoreria_estratti_apertura` (default 2026-01-01): prima solo consultazione; saldo di apertura =
  aperte in Passcom + fatture precedenti pagate dopo (anche rate che citano il numero; la numerazione riparte
  ogni anno: la citazione vale per la fattura dopo l'apertura con lo stesso numero già emessa al giorno del pagamento,
  v4.52.1, NEST 'saldo FT 112' del 2026).
  Numero citato: corto solo dopo 'FT'/'FATT'; lungo e distintivo (≥ 6 caratteri con cifre) anche da solo (v4.53.1:
  ALD 'SDD INR1571868', importo uguale ogni mese → il ripiego per importo non bastava). Vale anche per la modalità Check.
  Numero con sezionale ('3/1321'): vale anche il solo progressivo dopo 'FT'/'FATT' ('Saldo Ft 1321', v4.56.1:
  HOTELPERFORMANCE, la ft 3/54 del 2026 di pari importo prendeva il pagamento della 3/1321 del 2025).
  Anche una **nota di credito dopo l'apertura** chiude una fattura di prima di pari importo ("stornata dopo con nota di
  credito", v4.53.2: Caffè Pascucci, fattura sbagliata del 31/12/2025 stornata il 31/01/2026). Una fattura (TD01/TD24)
  con **importo negativo** è una nota di credito: in Dare, "emessa come fattura con importo negativo" (11 al 06/12/2026). Contanti presunti (MP01 chiusa
  in Passcom senza pagamento) solo prima dell'apertura. Flag "Considera chiuso l'anno precedente" per anno.
- Assegnazione pagamenti: scelta a mano > abbinamento > IBAN > alias > nome (spareggio sulle parole identiche).
- **Restituzioni a clienti** (caparre rese, conti errati, cauzioni, penali OTA: rimborsi di pagamenti anticipati, il
  conto caparre della contabilità qui non si usa): a un fornitore solo con prova certa — scelta a mano, abbinamento,
  IBAN delle sue fatture, nome imparato — perché allora è un soggetto con partita IVA e va in contabilità; mai per
  somiglianza del nome (`CATEGORIE_SOLO_PROVE_CERTE`, `assegna_movimenti(solo_certi=…)`: "cesare tagietti" andava su
  CESAR S.P.A., "alessio verde" su ALES&CO). Altrimenti restano fuori dagli estratti e dai «Pagamenti forse di questo
  fornitore» (`dati["solo_certi"]`).
- «Pagamenti forse di questo fornitore» (`possibili_pagamenti()`, prima parola del nome in comune): «Sono suoi» impara
  il nome; «Non sono suoi» (v4.55.0, `POST /fornitori/{piva}/non-suoi {movimenti, categoria_id?}`) li rende di nessun
  fornitore (piva NULL, non più proposti ovunque) e, se scelta, dà la categoria a mano (`cambia_categoria()`).
  Esclusi giroconti, tassa di soggiorno, F24, stipendi, mutuo (`CATEGORIE_NON_FORNITORI`). Movimento tolto a mano =
  riga in `tesoreria_movimenti_fornitore` con piva NULL (es. riaddebito Du Parc, movimento 5252).
- **Acquisti Amazon da venditori esterni (v4.51.0–4.51.1)**: addebiti SDD di Amazon Payments ("AMZN Mktp",
  `e_marketplace()`) mai assegnati per nome (andavano a DM EUROPE per "EUROPE"); scelta a mano e abbinamento restano
  prima. `assegna_marketplace()`, ogni fattura paga un addebito:
  1. **numero d'ordine** (`marketplace_ordine`): l'utente scrive in Amazon Business un progressivo `NN-AA` (foglio Google
     "Ordini amazon business 2026", colonna A); Amazon lo mette nella causale SEPA ("SEPA 11-26 AMZN Mktp…",
     `ordine_nel_movimento()`) e il venditore nell'XML (`<IdDocumento>` di DatiOrdineAcquisto, `RE_ORDINE_XML`).
     Serve anche lo stesso importo e la data entro 60 gg (il progressivo a volte è sbagliato, es. "35-25" nel 2026);
  2. **importo e data** (`marketplace`): una fattura di pari importo da −3 a +10 giorni (o più dello stesso venditore:
     la più vicina). Serve per le integrazioni estere TD16–19, che non hanno il numero d'ordine (imponibile e data
     della fattura originale, via `fatture_candidate()`).
  Candidate: integrazioni estere e fatture con un numero d'ordine Amazon o un progressivo nell'XML, **Amazon compresa**
  (molti addebiti Amazon Payments pagano fatture di Amazon Business); escluse le fatture pagate con carta. Gli altri,
  dall'apertura, vanno in «Pagamenti da assegnare» (`tipo` amazon, fatture di pari importo entro 60 gg proposte).
  Il codice dopo "AMZN Mktp IT" è un riferimento di pagamento, non il numero d'ordine. Al 06/12/2026: 2026 tutti i 24
  abbinati (21 per numero), 2025 72 su 78; saldi di Amazon Business e DM Europe a zero. Il foglio Google non si importa:
  il progressivo arriva già da banca e XML.
- **Contanti = uscita della Cassa di Corrispettivi** (`cassa_movimenti` rettifica negativa, unico dato) collegata con
  `tesoreria_contanti`; "Pagata in contanti" la crea (serve permesso Cash Flow modificare **e** admin). Effetto: stato
  `pagata_manuale` "In contanti (Cassa)".
- Uscita di contante al fornitore **senza fatture** documentata da scontrino: `tesoreria_contanti.scontrino` (`PUT
  /contanti/{cassa_id}/scontrino {scontrino}`, 400 se collegata a fatture), stessa riga `scontrino` in Avere
  nell'estratto; resta se si ricollega lo stesso fornitore senza fatture, cade collegando fatture.
- **Assegni (v4.49.0)**: la banca non riporta il beneficiario (`13//00`, "Vs assegno n."). Assegni emessi dall'apertura
  senza fornitore → Fornitori → «Pagamenti da assegnare» (`tipo` assegno) con i fornitori proposti per importo
  (`proposte_per_importo()`: fattura, o nota di credito per le entrate, di pari importo entro 120 giorni; solo proposta,
  mai automatico). Qualsiasi movimento si assegna anche da Movimenti → Dettagli → «Fornitore nell'estratto conto»
  (`GET|PUT|DELETE /fornitori/movimenti/{id}`): es. assegno versato di Adriagelo (nota di credito 341/Z, movimento del
  05/05/2026). Uscite scelte a mano entrano anche se non sono bonifici/Ri.Ba./SDD/assegni; dalle entrate non si impara
  il nome in banca (chi versa non è il fornitore). Rimborsi riconosciuti anche da "note di credito" (plurale).
- **Aprire le fatture dall'estratto (v4.49.1)**: le righe fattura, nota di credito e quota non dovuta con `fattura_id`
  hanno la descrizione cliccabile (📄) che apre `VistaFattura` come in Fatture (anche in sola lettura). Le fatture solo
  Passcom non hanno documento; le righe dei pagamenti non aprono la fattura (scelta dell'utente: quasi mai si sa quale).
- Prestazioni: `dati_fornitori()` rifatto a ogni richiesta (nessuna cache), `parole()` e regex memorizzate.

## Estratti conto delle carte (v4.46.0, passo 1 di 3)
- Scopo: le singole spese con carta negli estratti fornitori ("strada B": file reali, niente "carta presunta").
  Tabelle `tesoreria_carte_import` + `tesoreria_carte_spese` (**non** tra i movimenti bancari: l'addebito mensile in
  banca resta l'unico movimento del consuntivo). `importo` > 0 uscita, < 0 accredito/storno/ricarica; `tipo` spesa |
  costo (bollo, quote, commissioni) | ricarica. Impronta unica per conto (liste sovrapposte entrano una volta).
- Conto riconosciuto dal **contenuto** del PDF (`riconosci()`) → `tesoreria_conti.formato_estratto` (amex → AMEX,
  bcc → CARTA_BCC, tasca → TASCA). API `/tesoreria/carte/import/anteprima|conferma` (409 se stesso file), storico
  `GET /carte/import`, `GET /carte/import/{id}/file`, `DELETE /carte/import/{id}?conferma=true`, `GET /carte/spese`.
- **Quadratura obbligatoria** (se non torna: 400, niente import). Amex: righe = addebiti − (accrediti − pagamento
  estratto precedente). BCC: ogni carta = "TOTALE OPERAZIONI" e saldo attuale = precedente − addebito + righe.
  TASCA (v4.50.0): righe = −"Totale Movimenti"; solo le righe prima di quel totale (dopo c'è la lista delle
  autorizzazioni, spese non ancora contabilizzate: avviso se «Totale Autorizzazioni» ≠ 0); senza totale → avviso.
- Lettura (`services/tesoreria_carte_parser.py`): pdfplumber `extract_text(layout=True)` **senza** `dedupe_chars`
  (toglierebbe la data BCC, stampata con caratteri doppi "2 288//0055//22002266" → 28/05/2026). Amex: "CR" sulla riga
  o sotto = accredito; riga "ADDEBITO IN C/C SALVO BUON FINE" saltata. BCC: spesa in valuta = descrizione sopra,
  "20,00 USD" sotto; bollo e quote in testa senza carta; carte 3840 Elisa, 7293 Gino, 4958 aggiuntiva. TASCA: punto
  decimale, spese negative nel file (invertite), commissione della ricarica = riga di costo; descrizione tagliata a
  "Totale Movimenti" (il piè di pagina finiva nell'ultimo movimento).
- Saldo carte di credito: l'import scrive il saldo alla **data di chiusura = importo dovuto** (origine `import`,
  `carte_import_id`) e cancella i saldi **manuali** dalla chiusura a +27 giorni (mostrati in anteprima; eliminando
  l'import non tornano). **Prepagata (v4.50.0)**: saldo = «Disponibilità» stampata in testa alla lista, alla **data di
  creazione del PDF** (metadati `CreationDate` = quando è stata scaricata, non la fine del periodo: la lista può
  arrivare a un giorno prima); sostituisce solo il saldo manuale di quel giorno; senza data o disponibilità → avviso,
  saldo a mano. Il saldo non si ricostruisce sommando i movimenti (liste con buchi tra fine periodo e download,
  nessun saldo iniziale). Attività: Amex/BCC fatte solo con il PDF (`periodo_a`), TASCA con PDF o saldo a mano.
- **Attribuzione ai fornitori (v4.47.0)**: `carte_attribuite(db, fatture)` (`routers/tesoreria_carte_fornitori.py`) è
  l'unico punto, nel contesto delle fatture (`ctx["carte"]`). Regole (`services/tesoreria_carte_attribuzione.py`), la
  prima che trova vince: scelta a mano sulla spesa (`tesoreria_carte_spese_fornitore`, piva NULL = scontrino) > nome in
  carta imparato (`tesoreria_carte_nomi`, `nome_carta()` toglie cifre, codice dopo `*`, sigle web/societarie) > una
  sola fattura di pari importo da −3 a +20 giorni (importi tondi, multipli di 50 €, solo con nome simile) > nome
  uguale a un solo fornitore. Per le integrazioni estere (TD16–19) importo = imponibile e data = fattura originale
  (`data_spesa()`). Una fattura è pagata da una spesa sola. Costi e ricariche mai attribuiti.
- Effetti: fattura XML e scadenze Passcom collegate → `pagata_carta` (fuori dai debiti della previsione; `pagata_come`
  = nome della carta, data = giorno della spesa). Estratto fornitore: righe `carta` "Pagata con … – descrizione"
  (storni in Avere), chiave `S:{id}`. "Carta presunta" (fornitori sempre con carta) solo fuori dalla **copertura** =
  giorni coperti dagli estratti di tutte le carte di credito (oggi 07/01–06/11/2026).
- Fatture mensili (Google): molte spese senza fattura di pari importo, il saldo dell'estratto torna sui totali.
- API: `GET /carte/da-assegnare` (gruppi per nome in carta con proposte + riepilogo per regola), `GET
  /carte/spese-fornitori`, `PUT|DELETE /carte/spese/{id}/fornitore`, `GET|PUT|DELETE /carte/nomi`.
- Dati: TASCA = solo spese dei dipendenti (giugno–agosto), Lidl fa una fattura per scontrino; "C C MISANO" = Arca
  Commerciale; Metro DUESSELDORF = METRO Markets (venditore a volte Onorato).
- **Schermate (v4.48.0)**: "Import e saldi" → «Estratti conto delle carte (PDF)» (`ImportCarte.jsx`: anteprima con
  quadratura, righe, saldi a mano sostituiti; storico con PDF ed elimina); «Saldi delle carte e prepagate» mostra anche
  i saldi degli estratti (badge, non eliminabili; `GET /saldi?solo_carte=true`). Fornitori → «Spese con carta da
  assegnare» (`SpeseCartaDaAssegnare.jsx`): per gruppo «Assegna e ricorda il nome» (`PUT /carte/nomi`) o «Solo queste
  spese» (`PUT /carte/spese/fornitore {ids, piva}`), per spesa «Assegna questa»; scelta "Nessun fornitore (scontrino)".
  Estratto: riga carta con «Non è suo» (`{da_assegnare: true}`, salvato come piva `''`: torna in lista e l'automatico
  non la riprende) e «Automatico» se scelta a mano. Admin → Cash Flow → «Nomi in carta» (`?s=tes-carte-nomi`): cambia
  fornitore o «Dimentica».
- **Scontrino del fornitore (v4.54.0)**: spesa che resta del fornitore ma senza fattura elettronica (farmacia,
  supermercato, piccoli negozi). `tesoreria_carte_spese_fornitore.scontrino` True/False a mano (`PUT
  /carte/spese/{id}/scontrino {scontrino: true|false|null}`; se la spesa non ha scelta a mano la crea con il fornitore
  attuale), NULL = come il nome in carta: `tesoreria_carte_nomi.scontrino` «di solito scontrino» (solo con un fornitore;
  checkbox in Admin → Nomi in carta) vale quando non c'è una fattura di pari importo nella finestra. La spesa con
  scontrino non paga fatture. Nell'estratto: riga `scontrino` in Avere di pari importo, chiave `SC:` + chiave del
  pagamento (`riga_scontrino()`), collegamento certo nel Check; il pagamento non chiude fatture prima dell'apertura.
  Pulsante «Scontrino»/«Annulla scontrino» sulla riga carta o contanti, solo in modalità Check (Annulla = `false`, si
  aspetta la fattura anche col nome).

## Trappole note
- Mai `toISOString()` per le date; campi data che salvano subito → `InputDataSalvata` (all'uscita), il backend rifiuta
  anni < 2000.
- L'XML CBI non ha i giorni senza movimenti: "arriva a fine mese" usa una tolleranza (4 gg).
- Nessun passaggio di dati fiscali o bancari a servizi esterni (né AI): lettori deterministici nel backend.
- Eliminare un import cancella i movimenti che lui ha inserito per primo, anche se un import successivo li conteneva.
- Gli F24 in banca sono una cifra unica ("Delega Unificata"): nessuna ripartizione per tributo dalla banca.

## Da fare / aperti
- Ritmo di incasso da più stagioni (dalla previsione della stagione 2028: stagioni 2026 e 2027, media pesata 2:1). La
  stagione 2025 non va usata come riferimento.
- Aperto: usare il Forecast per gli incassi futuri? (verificare IVA inclusa/esclusa e confronto con la banca).
- Fase 4 C e D (criteri sopra). Carte: passi 2 e 3 (sezione "Estratti conto delle carte").
- Da fare dall'utente: caricare i PDF fiscali storici dalla scheda, poi svuotare `uploads/tesoreria_campioni/fisco`;
  a gennaio aggiornare il credito IVA dal bilancio di verifica (conti 415.00011 + 212.00001); alla dichiarazione
  azzerare la riga del residuo.

## Collegamenti con altri moduli (lettura solo tramite queste funzioni)
- Corrispettivi → Cassa: `riepilogo_cassa()` in `_contanti()` di `tesoreria_report.py` (usa `saldo_corrente`,
  `mesi[-1].mese`, `saldo_iniziale.data`); uscite di contante lette e create in `tesoreria_contanti.py` (`_uscite()`,
  `pagate_contanti()`: se cambiano tipi/segni della Cassa in `_parse_body()`, aggiornarle).
- Corrispettivi → tassa di soggiorno e IVA vendite: `report_fatturati()` (`_tassa_incassata_per_mese()` in
  `tesoreria_kpi.py`, `vendite_iva_per_mese()` in `tesoreria_iva.py`); export con `_risposta_tabella()`/`_pdf_tabella()`
  di `corrispettivi_documenti.py`.
- Dipendenti: `netti_per_mese()` e `costi_f24_per_mese()` di `routers/dipendenti.py`.
- USALI contabile: `risultato_per_mese()` di `services/usali_contabile_kpi.py` (IRES).
- Forecast: `indice_welcome()` legge `prenotazioni_cancellate`; `routers/prenotazioni.py` chiama `aggiorna_caparre()`.
- Budget (entrate) e WAVE `lordo_storico_anno()` in `_ricavi_e_budget()`; stagioni `hotel_seasons` (mesi completi IVA).
- Attività ricorrenti: `_evidenze()` legge `tesoreria_fatture_import.ricezione_a`, previsioni salvate, `credito_iva_aggiornamenti`, documenti fiscali.
- Moduli/permessi: `app/permessi.py`.
