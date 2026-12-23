import { useState } from 'react'
import TabImport from './produzione/TabImport'
import TabGiornaliera from './produzione/TabGiornaliera'
import TabCanali from './produzione/TabCanali'
import TabTrattamenti from './produzione/TabTrattamenti'
import TabTipoOspite from './produzione/TabTipoOspite'
import TabReportMensile from './produzione/TabReportMensile'
import TabConteggioPasti from './produzione/TabConteggioPasti'
import TabRicaviCamere from './produzione/TabRicaviCamere'
import TabOccupazioneConsumi from './produzione/TabOccupazioneConsumi'
import TabTest from './produzione/TabTest'
import { isAdmin, LS_TAB, LS_LORDO } from '../utils/produzioneHelpers'
import { PageHeader, Tabs, ToggleIva } from '../components/ui'
import { schedaRichiesta, useSchedaDaUrl } from '../hooks/useSchedaDaUrl.js'

const TABS_BASE = [
  { id: 'prod-import', label: 'Import' },
  { id: 'prod-giornaliera', label: 'Produzione giornaliera' },
  { id: 'prod-canali', label: 'Analisi canali' },
  { id: 'prod-trattamenti', label: 'Analisi trattamenti' },
  { id: 'prod-tipo-ospite', label: 'Analisi tipo ospite' },
  { id: 'prod-mensile', label: 'Report mensile' },
  { id: 'prod-conteggio-pasti', label: 'Conteggio pasti' },
  { id: 'prod-ricavi-camere', label: 'Ricavi camere' },
  { id: 'prod-occupazione', label: 'Occupazione e Consumo' },
]
const TABS_ADMIN = [...TABS_BASE, { id: 'prod-test', label: 'Dati di test' }]

// Tutte le tab di questo modulo mostrano il toggle IVA globale, tranne quelle che non
// mostrano importi (Import/Dati di test) o mostrano quantità, non ricavi (Conteggio pasti,
// Occupazione e Consumo)
const TAB_SENZA_TOGGLE_IVA = new Set(['prod-import', 'prod-test', 'prod-conteggio-pasti', 'prod-occupazione'])

export default function StatisticheProduzione() {
  const tabsDisponibili = isAdmin() ? TABS_ADMIN : TABS_BASE
  const [tab, setTab] = useState(() => schedaRichiesta(tabsDisponibili) || localStorage.getItem(LS_TAB) || 'prod-giornaliera')
  const [lordo, setLordo] = useState(() => {
    const v = localStorage.getItem(LS_LORDO)
    return v === null ? true : v === 'true'
  })

  const cambiaTab = (id) => {
    setTab(id)
    localStorage.setItem(LS_TAB, id)
  }
  useSchedaDaUrl(tabsDisponibili, cambiaTab)
  const cambiaLordo = (v) => {
    setLordo(v)
    localStorage.setItem(LS_LORDO, String(v))
  }

  return (
    <div>
      <PageHeader title="Statistiche Produzione">
        {!TAB_SENZA_TOGGLE_IVA.has(tab) && <ToggleIva lordo={lordo} onChange={cambiaLordo} />}
      </PageHeader>

      <Tabs tabs={tabsDisponibili} value={tab} onChange={cambiaTab} />

      {tab === 'prod-import' && <TabImport />}
      {tab === 'prod-giornaliera' && <TabGiornaliera lordo={lordo} />}
      {tab === 'prod-canali' && <TabCanali lordo={lordo} />}
      {tab === 'prod-trattamenti' && <TabTrattamenti lordo={lordo} />}
      {tab === 'prod-tipo-ospite' && <TabTipoOspite lordo={lordo} />}
      {tab === 'prod-mensile' && <TabReportMensile lordo={lordo} />}
      {tab === 'prod-conteggio-pasti' && <TabConteggioPasti />}
      {tab === 'prod-ricavi-camere' && <TabRicaviCamere lordo={lordo} />}
      {tab === 'prod-occupazione' && <TabOccupazioneConsumi />}
      {tab === 'prod-test' && isAdmin() && <TabTest />}
    </div>
  )
}
