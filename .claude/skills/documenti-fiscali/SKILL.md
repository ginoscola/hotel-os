---
name: documenti-fiscali
description: Elabora i documenti fiscali "da verificare" di HotelOS (Cash Flow → Documenti fiscali) che il lettore automatico non ha riconosciuto o non ha letto con certezza — dichiarazioni IVA, Redditi SC, IRAP, avvisi TARI, scansioni. Usare quando l'utente scrive /documenti-fiscali o chiede di elaborare documenti fiscali caricati in HotelOS.
---

# Documenti fiscali da verificare (Cash Flow HotelOS)

I PDF si caricano in HotelOS (Cash Flow → Documenti fiscali). Il backend legge da solo dichiarazioni IVA, Redditi SC,
IRAP e avvisi TARI quando sono PDF con testo nel formato atteso. Tutto il resto resta in stato **`da_verificare`**:
qui lo legge Claude. Regola fissa: **Claude non inserisce mai dati fiscali direttamente**. Scrive la lettura sul
documento, che passa a "da confermare", e la **conferma la fa l'utente in HotelOS**, che vede prima/dopo di ogni valore.

Prima di iniziare leggere `docs/moduli/tesoreria.md`, sezione "Documenti fiscali" (regole del credito IVA, valori
attesi, storico dei dati già inseriti).

## 1. Elenco dei documenti da verificare

Dal backend (venv attivo, cartella `backend/`), in sola lettura:

```bash
cd /srv/progetti/hotel-os/backend && source venv/bin/activate && python -I - <<'EOF'
import sys; sys.path.insert(0, '.')
from app.database import SessionLocal
from app.models.tesoreria import TesoreriaDocumentoFiscale as D
from app.routers.tesoreria_shared import storage_dir
db = SessionLocal()
for d in db.query(D).filter(D.stato == 'da_verificare').order_by(D.id):
    print(d.id, d.nome_file, '|', d.descrizione, '|', d.motivo, '|', storage_dir() / d.percorso)
db.close()
EOF
```

Nessun documento → dirlo all'utente e fermarsi.

## 2. Leggere ogni PDF

Con lo strumento Read (PDF) o `pdfplumber` (scansioni: Read mostra le pagine come immagini). Per ogni documento
ricavare **tipo, anno d'imposta, data di presentazione/avviso, quadro e valori** secondo questa tabella (gli stessi
campi del lettore automatico in `backend/app/services/tesoreria_documenti_parser.py`):

| Tipo | `tipo` | `quadro` | `valori` | Dove si legge |
|---|---|---|---|---|
| Dichiarazione IVA | `iva` | `None` | `{"credito_iva": "57266.00", "debito_iva": "0", "tipo_dichiarazione": "ordinaria" \| "correttiva" \| "integrativa"}` | rigo VL33 (credito), VL32 (debito) |
| Redditi SC, quadro RN | `redditi_sc` | `"RN"` | `{"ires": "4143.00"}` | rigo RN17 «IRES dovuta» |
| Redditi SC, altri quadri | `redditi_sc` | es. `"RF"` | `{}` (solo archivio) | — |
| IRAP | `irap` | `"IR"` | `{"irap": "4719.00"}` | rigo IR21 «Totale imposta» |
| Avviso TARI | `tari` | `"acconto"` \| `"conguaglio"` | `{"numero": "4553", "fase": "conguaglio", "totale": "19044.00", "rate": [{"numero": "RATA UNICA", "scadenza": "2026-12-01", "importo": "19044.00"}]}` | tabella «Riepilogo e scadenze dei versamenti»; se c'è la RATA UNICA, solo quella |

- Anno d'imposta = «Periodo d'imposta» (il modello è l'anno dopo: IVA 2026 = anno 2025). `data_presentazione` =
  data dell'«Identificativo dichiarazione … del gg/mm/aaaa» (TARI: data dell'avviso).
- Importi come stringa con il punto decimale, senza separatore delle migliaia.
- Controlli: IVA VL39 = VL33 − VL37; Redditi RN17 = RN9 − RN10 − RN16; IRAP IR21 ≈ acconti IR25 + debito IR26 −
  credito IR27; TARI somma rate = totale. Se un controllo non torna o il documento è intestato a un'altra società,
  **non scrivere la lettura**: spiegarlo all'utente.
- Quietanze F24 e modelli F23 (`f24`/`f23`, v4.42.0) li legge HotelOS e sono **solo archivio**: non si scrivono
  letture. Da verificare restano il modello F24 compilato (non la quietanza: chiedere la quietanza dal cassetto
  fiscale, il file si archivia senza dati) e le quietanze intestate ad altri (es. pagate per conto terzi): proporre
  «Archivia senza dati».
- Documento che non è di questi tipi (es. lettere dello studio): proporre «Archivia senza dati» da HotelOS o
  «Togli», non inventare un tipo.

## 3. Mostrare all'utente e chiedere l'ok

Una tabella: id, file, tipo riconosciuto, anno, valori letti, controlli fatti, dubbi. Per IRES/IRAP/credito IVA
indicare anche il valore oggi nei Dati fiscali (`leggi_parametri(db)` di `app/routers/tesoreria_impegni.py`) e la
differenza. **Aspettare l'ok esplicito** (anche per riga).

## 4. Scrivere la lettura (solo dopo l'ok)

```bash
cd /srv/progetti/hotel-os/backend && source venv/bin/activate && python -I - <<'EOF'
import sys; sys.path.insert(0, '.')
from datetime import date
from app.database import SessionLocal
from app.routers.tesoreria_documenti import imposta_lettura
db = SessionLocal()
imposta_lettura(db, 12, tipo="irap", anno_imposta=2025, quadro="IR", valori={"irap": "4802.00"},
                data_presentazione=date(2026, 10, 20), descrizione="IRAP 2026 (anno 2025), quadri IC, IR, IS")
db.commit(); db.close()
EOF
```

Il documento passa a «Da confermare» con la nota «Letto da Claude». Poi dire all'utente: **Cash Flow → Documenti
fiscali → controllare la colonna «Cosa succede» → Conferma**. La conferma inserisce i dati, ricalcola il calendario
fiscale, spunta l'attività dello scadenziario e archivia il PDF. Non chiamare `conferma_documento()` da qui.

## 5. Se serve qualcosa che HotelOS non sa fare

Un tipo di documento nuovo che torna ogni anno → proporre all'utente di aggiungerlo al lettore
(`tesoreria_documenti_parser.py` + `proposta()` in `routers/tesoreria_documenti.py`, con test su PDF finti). Le
regole del progetto (CLAUDE.md, strategia prima del codice) valgono anche qui.
