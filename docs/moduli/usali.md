# Modulo USALI — riferimento

Schede di `Usali.jsx`: Conto Economico, Movimenti Attivi, Conto Economico contabile, Food & Beverage.
**Questo file = regole valide oggi.** Storia, iterazioni scartate e numeri di verifica: `usali-diario.md`.

## Conto Economico (`routers/usali.py`, `UsaliContoEconomico.jsx`)
- **Mesi con contabilità importata** → `voci_da_contabile()` (`services/usali_contabile_ce.py`): ricavi Camere/F&B/
  Altri reparti/Ricavi vari dai conti; costi con corrispondenza fissa reparto/conto → voce (`voce_interna()`: Camere →
  appalto/lavanderia/consulenze/altri; F&B → costo del venduto per categoria food/beverage, attrezzature, resto in
  **Altri costi F&B** `altri_costi_fnb`; Costi Generali → amministrativo, manutenzioni, informatica, utenze, vendite e
  marketing). Voci manuali di quei mesi ignorate (restano in DB, reversibile); `PUT /usali/voce` su un mese contabile →
  409. Risposta con `voci_auto` e `contabile`. Conti alimentari non classificati in Categorie KPI finiscono in "Altri
  costi F&B" (classificarli sposta la cifra).
- **Costo del lavoro per reparto sempre dai cedolini** (centri di costo Dipendenti); differenza personale contabile −
  cedolini in "Costo del lavoro non suddiviso" (anche negativa) → **EBITDAR = GOP contabile** (`differenza_gop`, avviso
  se ≠ 0).
- **F — Costi non operativi** tra GOP/EBITDAR ed EBITDA: `affitti` (conto con "affitt") e `altri_non_operativi` (tutto
  il resto, compreso il conto di transito "Acquisto Voucher per dipendenti") → **G — EBITDA = EBITDA contabile**
  (`differenza_ebitda`). Deprezzamenti esclusi. KPI `ebitda_pct` con range in Admin (`_leggi_kpi_config()` completa le
  config salvate con i default dei KPI aggiunti dopo).
- **Mesi senza contabilità** → `_dati_fonti_interne()` (PMS/corrispettivi + cedolini + voci manuali); periodi misti
  sommati per intervalli contigui (`_intervalli()`). Una voce manuale non salvata per il mese finale vale 0.
- **Maremosso accorpato su Du Parc** (stessa azienda e P.IVA): `STRUTTURE_RISTORANTI = ['BON']`. `ricavi_fnb` DPH =
  pacchetto da `daily_revenue`; riga **"Ricavi ristorante e bar — clienti esterni"** (`ricavi_fnb_esterni`, solo DPH) =
  `_ricavi_ristorante(db, 'MMS', …)` (vuota nei mesi contabili: la contabilità non separa ospiti ed esterni). Costo del
  lavoro F&B DPH = DPH + MMS (`_lavoro_fnb_dph_con_maremosso()`). Nessun blocco "KPI Ristoranti", niente colonne
  `MMS`/`RISTR`. Se un giorno servisse una colonna Maremosso: la ripartizione proporzionale è già stata provata e
  scartata (vedi diario).
- Centri di costo: `MMS` (struttura) → `MMS_FNB` → `MMS_CUCINA`/`MMS_SALA`/`MMS_BAR` (`usali005_2026`, stessi id dei
  vecchi `DPH_*`); Colazioni e Pasticceria su DPH. `usali_cc_voce_mapping` in `app_config` è per `code`. Tutto è
  calcolato live: lo spostamento vale anche per i mesi passati. Dipendenti e Movimenti Attivi mostrano ancora
  Maremosso distinto.
- Letture dai Corrispettivi per **data di competenza** (`data_competenza_col()`).

## Conto Economico contabile (export GoProfit, prefix `/usali/contabile`)
- Coppia xlsx + csv Flexmonster per struttura (DPH, CLB, INT, BON), da gennaio all'ultimo mese chiuso. Filtri GoProfit:
  `AnnoDa`, `MeseDa=1`, `ValorePeriodo` = n. mesi, `DataCampoTabella=DataCompetenza`, `NumeroStrutture=1`; «Mostra tutti
  i numeri» e «tutti i conti» sì, «livello fornitore» no, tutte le righe espanse. Attività ricorrente mensile.
- Modelli `models/usali_contabile.py`: `usali_struttura_gestionale` (id gestionale → struttura: **128 DPH, 129 CLB,
  248 INT, 247 BON**), `usali_import` (sha256, file originali), `usali_riga` (conto × mese, grezzo, `percorso`),
  `usali_segmento`/`usali_regola_segmento`, `usali_categoria_kpi`. Strutture come `struttura_code` (BON/MMS non sono in `hotels`).
- ⚠️ **`usali_riga.importo` è `Numeric(14,4)`**: il gestionale ripartisce con frazioni di centesimo; arrotondare solo
  in presentazione.
- Parser `parse_export(xlsx, csv=None)`: gerarchia dal rientro (`alignment.indent`); **foglia = riga la cui successiva
  ha rientro ≤** (esistono foglie a zero); subtotali sulle intestazioni ignorati ma verificati (`_verifica_subtotali`,
  altrimenti "riesportare con tutte le righe espanse"); quadratura con il "Gran Totale" (±0,01) o `ErroreImportUsali`.
  Sezioni: Ricavi Operativi, Costi Operativi, Costi Generali, Non Operativi, Deprezzamenti (primo nodo dalla radice).
  CSV solo arricchimento (abbinato per indice con verifica del nome, altrimenti scartato con avviso); solo CSV → rifiutato.
- Segmenti calcolati **in lettura** (`assegna_segmenti()`): priorità, somma 100%, riga non coperta → errore;
  `percorso_prefisso` contiguo case-insensitive; `valida_dal/al` 'YYYY-MM'.
- Endpoint: `POST /anteprima` (admin, `_anteprima/{token}` 24 h, confronto con i mesi già presenti), `POST /conferma`
  (409 stesso sha; in una transazione sostituisce i (struttura, anno, mese) del file: l'ultimo import vince),
  `GET /import`, `GET /import/{id}/file/xlsx|csv`, `DELETE /import/{id}?conferma=true` (i mesi tornano "non
  importati", l'import sostituito prima non torna), `GET /strutture|segmenti|periodi`, `GET /report`,
  `GET /report/export` (xlsx), `GET /kpi`, `GET|POST /categorie-kpi`, `PUT|DELETE /categorie-kpi/{id}`,
  `GET /categorie-kpi/non-categorizzati`.
- File in `uploads/usali_contabile/{struttura}/{anno}/` (env `USALI_CONTABILE_DIR`, altrimenti `HOTELOS_UPLOADS_DIR/usali_contabile`);
  `percorso_xlsx`/`percorso_csv` nel DB relativi a `_storage_dir()` (`app/utils/archivio.py`). **ACL per `hotelos`** (rifarle se
  si ricrea la cartella). Export caricati a mano in `uploads/usali_export_originali/`: **mai file xlsx/csv sciolti in
  `uploads/`** (li legge la scansione massiva di Revenue, `test_bulk_scan_cartella_uploads`).
- Report `costruisci_report()`: righe con `id`/`parent`/`livello`/`tipo`, profitti per reparto, GOP, Non Operativi,
  EBITDA, Deprezzamenti, Reddito Netto; colonne per mese (`None` = non importato, mai 0), totale, % ricavi,
  progressivo, anno precedente + Δ.
- **KPI** (`services/usali_contabile_kpi.py`): camere da `daily_revenue` (`produzione_mensile()`); stato mese `ok` /
  `chiuso` (fuori stagione: solo costi) / `mancante` (KPI per camera `None`) / `non_applicabile` (BON). KPI per camera
  sui soli mesi `ok` (Σ/Σ), rapporti sugli importi su tutti i mesi; ADR/RevPAR con i **ricavi camere contabili**.
  `risultato_per_mese()` è usata dal Cash Flow (IRES).
- Categorie KPI: match case-insensitive sul nome conto, regola con reparto vince sulla generica; food/beverage solo in
  Costi Operativi > F&B, commissioni solo in > Camere. Admin `?s=usali-categorie-kpi`.
- "Acquisto Voucher per dipendenti" = conto di transito (deve azzerarsi con i voucher in busta paga), mai in personale.
- Budget non collegabile (è settimanale e senza costi).
- Frontend `pages/usaliContabile/`: `TabellaCE.jsx` (righe espandibili, classi `ui-riga-*`, negativi rossi, export solo
  xlsx con pulsante proprio), `KpiCE.jsx`, `ImportCE.jsx`; euro con `formatEuroIntero()`. Fixture
  `tests/fixtures/usali/export-1.xlsx` + `pivot-1.csv`.

## Food & Beverage (`pages/usaliFnb/`, `services/usali_fnb.py`, prefix `/usali/fnb`)
- Per **punto vendita**: DPH Colazione, Ristorante Mare Mosso (Ospiti Du Parc / Clienti esterni), Bar; CLB/INT
  Colazione, Ristorante, Bar; BON punto unico. Sotto-schede Riepilogo (export), Andamento, Coperti, Materia prima,
  Costo pasto (`GET /costo-pasto`, DPH/CLB/INT insieme). Endpoint `GET /report[/export]`, `/materia-prima`,
  `/costo-pasto`, `GET|PUT /coperti`, `GET|PUT /parametri`. Sola lettura sugli altri moduli.
- Fonti: costi da contabilità (`punto_contabile()`, `categoria_di()`); personale dai **cedolini** (`_carica_cedolini()`,
  reparto → punto con `punto_default_cc()`, modificabile in Admin `?s=usali-fnb`, `usali_fnb_parametri.cc_punto`);
  ricavi da Produzione (imponibile; per DPH anche reparto 'Maremosso' di ogni struttura) + MMS/BON esterni dai
  corrispettivi manuali ÷ 1,10; coperti = pasti `conta_come_pasto` (colazione = trattamento + extra), MMS = coperti
  totali dal gestionale Menu inseriti per mese (esterni = Menu − pasti ospiti, negativo → avviso), BON = scontrini
  (`usali_fnb_coperti`).
- **Pranzo e cena non separati** (stesso costo; `pranzi`/`cene` solo informativi). Ospiti/esterni Mare Mosso: costi
  **stimati** per coperti (badge "stima").
- **Rapporti** (`_somma()`): numeratore e denominatore sui soli mesi in cui esistono entrambi; per coperto anche i mesi
  con costi **senza vendite** (avvio/chiusura stagione); esclusi i mesi con vendite ma senza pasti. Coperti di punti
  diversi non si sommano.
- Avvisi: ricavi F&B contabili < 50% dei gestionali, coperti MMS o scontrini BON mancanti. Costi = acquisti, non
  consumi (nessuna rimanenza).

## Movimenti Attivi (`UsaliMovimentiAttivi.jsx`)
- Tabella Reparto/Conto/Imponibile mensile **per struttura** (DPH/CLB/INT/BON; MMS è dentro DPH).
- Righe configurabili in `usali_movimenti_righe` (struttura_code, reparto, conto, riga_code, tipo,
  categoria_produzione, aliquota_iva, ordine, attivo), Admin `?s=usali-movimenti`; endpoint
  `GET|POST /usali/movimenti-righe`, `PUT|DELETE /usali/movimenti-righe/{id}`.
- Tipi: **manuale** (in `usali_voci_manuali`, prefisso `mov_`, `GET|PUT /usali/movimenti-attivi`) o **auto** (mai
  salvate, PUT → 400): `auto_produzione` (Σ imponibile `prod_righe` per struttura e categoria), 
  `auto_corrispettivi_penali` (DPH/CLB/INT, annullati esclusi), `auto_maremosso` (solo DPH: reparto Welcome
  'Maremosso' di ogni struttura + pranzo/cena attribuiti a DPH), `auto_maremosso_esterni` (solo DPH: corrispettivi
  manuali MMS ÷ 1,10).
- Toggle IVA (`localStorage('usali_movimenti_lordo')`): righe auto con IVA reale dei documenti; righe manuali lordo =
  imponibile × (1 + `aliquota_iva`) (default 10%, `mov_shop_kmdimare` 22%); input sempre in imponibile.
- Restano manuali: Camere Gruppi, Pasticceria, Vino/Alcolici/Analcolici del Mare Mosso, tutto BON. Shop Km Di Mare è
  `auto_produzione` sulla categoria `shop_kmdimare` (serve il mapping dell'articolo Welcome + "Ricalcola categorie").
