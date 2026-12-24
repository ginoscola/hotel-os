import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'
import { URL_CORRISPETTIVI_V5, fmtD } from '../utils/corrispettiviHelpers'
import { Loading, Messaggio, SectionTitle, StatoVuoto, Table, Td, Th } from '../components/ui'

export default function TabImport() {
  const [storico, setStorico] = useState([])
  const [loadStor, setLoadStor] = useState(true)

  const caricaStorico = useCallback(async () => {
    try {
      const { data } = await api.get('/corrispettivi/import/storico')
      setStorico(data)
    } catch { /* storico di sola consultazione: lista vuota se non risponde */ }
    finally { setLoadStor(false) }
  }, [])

  useEffect(() => { caricaStorico() }, [caricaStorico])

  return (
    <div style={{ maxWidth: 860 }}>
      <Messaggio tipo="info">
        Dal 24/12/2026 la lista conti di Welcome si carica in <strong>HotelOS v5</strong>, insieme all'eliminazione degli
        import, alle correzioni dei documenti, agli incassi di Maremosso e Buona Onda e ai dati di test; qui resta la
        consultazione.{' '}
        <a href={`${URL_CORRISPETTIVI_V5}/import`} target="_blank" rel="noopener noreferrer">Apri l'import in HotelOS v5</a>
      </Messaggio>

      <SectionTitle as="h3">Storico import</SectionTitle>
      {loadStor ? (
        <Loading />
      ) : storico.length === 0 ? (
        <StatoVuoto>Nessun import effettuato.</StatoVuoto>
      ) : (
        <Table compact>
          <thead>
            <tr>
              <Th>Data import</Th><Th>File</Th><Th>Periodo</Th><Th>Strutture</Th>
              <Th num>Scontrini</Th><Th num>Fatture</Th><Th num>Esclusi</Th>
            </tr>
          </thead>
          <tbody>
            {storico.map(imp => (
              <tr key={imp.id}>
                <Td muted>{imp.created_at ? new Date(imp.created_at).toLocaleDateString('it-IT') : '—'}</Td>
                <Td style={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={imp.nome_file}>
                  {imp.nome_file || '—'}
                </Td>
                <Td style={{ whiteSpace: 'nowrap' }}>{fmtD(imp.data_da)} – {fmtD(imp.data_a)}</Td>
                <Td>{(imp.strutture_presenti || []).join(', ') || '—'}</Td>
                <Td num>{imp.n_scontrini}</Td>
                <Td num>{imp.n_fatture}</Td>
                <Td num style={{ color: imp.n_esclusi > 0 ? 'var(--color-warning-text)' : 'var(--color-text-subtle)' }}>{imp.n_esclusi}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  )
}
