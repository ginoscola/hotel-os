import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'
import { URL_CORRISPETTIVI_V5 } from '../utils/corrispettiviHelpers'
import { Loading, Messaggio, SectionTitle } from '../components/ui'

export default function TabTest() {
  const [stats, setStats] = useState(null)
  const [loading, setLoading] = useState(true)

  const carica = useCallback(async () => {
    try {
      const { data } = await api.get('/corrispettivi/admin/test-stats')
      setStats(data)
    } catch { /* riepilogo di sola consultazione: niente se non risponde */ }
    finally { setLoading(false) }
  }, [])

  useEffect(() => { carica() }, [carica])

  return (
    <div style={{ maxWidth: 560 }}>
      <SectionTitle as="h3">Gestione dati di test</SectionTitle>
      {loading ? <Loading /> : stats && (
        <Messaggio tipo="warn">
          <strong>Dati di test presenti nel database:</strong>
          <ul style={{ margin: '6px 0 0 16px', padding: 0 }}>
            <li>Import: {stats.imports}</li>
            <li>Documenti: {stats.documenti}</li>
            <li>Manuali: {stats.manuali}</li>
            <li><strong>Totale: {stats.totale}</strong></li>
          </ul>
        </Messaggio>
      )}
      <Messaggio tipo="info">
        Dal 24/12/2026 i dati di test dei corrispettivi si eliminano in <strong>HotelOS v5</strong>.{' '}
        <a href={`${URL_CORRISPETTIVI_V5}/dati-test`} target="_blank" rel="noopener noreferrer">Apri Dati di test in HotelOS v5</a>
      </Messaggio>
    </div>
  )
}
