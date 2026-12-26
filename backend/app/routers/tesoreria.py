"""Modulo Tesoreria (prefix /tesoreria): aggregatore sottile dei sotto-router per dominio.

- tesoreria_import.py     → import estratti conto XML CBI (anteprima/conferma/storico/file/elimina)
- tesoreria_movimenti.py  → elenco, export, segno straordinario (categoria e note in HotelOS v5)
- tesoreria_config.py     → conti, saldi, categorie, regole in sola lettura (scritture in HotelOS v5: 410)
- tesoreria_report.py     → posizione attuale con avvisi, consuntivo, soglie degli avvisi
- tesoreria_kpi.py        → scheda KPI
- tesoreria_scadenzario.py → import a fotografie dello scadenzario fornitori Passcom (Fase 2)
- tesoreria_abbinamenti.py → abbinamento scadenze ↔ banca, conferme, pagate a mano (Fase 2)
- tesoreria_scadenzario_report.py → stato delle scadenze, dettaglio fornitore, export per lo studio
- tesoreria_impegni.py    → impegni futuri: calendario fiscale, credito IVA, avviso TARI (Fase 3)
- tesoreria_piani.py      → affitti, mutuo, ricorrenti, interventi, carte: generano gli impegni (Fase 3)
- tesoreria_previsione.py → previsione di cassa per scenario, parametri di crescita (Fase 3)
- tesoreria_caparre.py    → caparre per mese di arrivo: riepilogo, coda di revisione, correzione (Fase 4a)
- tesoreria_fatture.py    → fatture ricevute (ZIP AdE): import, elenco con stato, da registrare (Fase 5)
- tesoreria_fatture_pdf.py → PDF delle fatture estere allegati alle autofatture TD16–19 (v4.57.0)
- tesoreria_import_stato.py → riga di stato degli import in "Import e saldi" (v4.58.0)
- tesoreria_iva.py        → IVA mese per mese da Corrispettivi e fatture SDI (Fase 5)
- tesoreria_documenti.py  → documenti fiscali in PDF: lettura, conferma, archivio (v4.41.0)
- tesoreria_fornitori.py  → estratti conto dei fornitori: elenco, estratto per anni, export, note (v4.43.0)
- tesoreria_contanti.py   → pagamenti in contanti = uscite della Cassa di Corrispettivi collegate (v4.43.0)
- tesoreria_isa.py        → rilevazione dati ISA per lo studio, un modulo PDF per struttura (v4.60.0)
Costanti e helper comuni in tesoreria_shared.py (permessi per modulo, classificazione).
"""

from fastapi import APIRouter

from app.routers import (
    tesoreria_config, tesoreria_import, tesoreria_kpi, tesoreria_movimenti, tesoreria_report, tesoreria_scadenzario,
    tesoreria_abbinamenti, tesoreria_impegni, tesoreria_piani, tesoreria_previsione, tesoreria_scadenzario_report, tesoreria_caparre,
    tesoreria_fatture, tesoreria_fatture_pdf, tesoreria_import_stato, tesoreria_iva, tesoreria_documenti, tesoreria_fornitori, tesoreria_contanti, tesoreria_carte, tesoreria_carte_fornitori,
    tesoreria_isa,
)

router = APIRouter(prefix="/tesoreria", tags=["tesoreria"])
router.include_router(tesoreria_import.router)
router.include_router(tesoreria_movimenti.router)
router.include_router(tesoreria_config.router)
router.include_router(tesoreria_report.router)
router.include_router(tesoreria_kpi.router)
router.include_router(tesoreria_scadenzario.router)
router.include_router(tesoreria_abbinamenti.router)
router.include_router(tesoreria_scadenzario_report.router)
router.include_router(tesoreria_impegni.router)
router.include_router(tesoreria_piani.router)
router.include_router(tesoreria_previsione.router)
router.include_router(tesoreria_caparre.router)
router.include_router(tesoreria_fatture_pdf.router)
router.include_router(tesoreria_import_stato.router)
router.include_router(tesoreria_fatture.router)
router.include_router(tesoreria_iva.router)
router.include_router(tesoreria_documenti.router)
router.include_router(tesoreria_fornitori.router)
router.include_router(tesoreria_contanti.router)
router.include_router(tesoreria_carte.router)
router.include_router(tesoreria_carte_fornitori.router)
router.include_router(tesoreria_isa.router)
