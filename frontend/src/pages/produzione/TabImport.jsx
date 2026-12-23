import { useState, useEffect, useCallback } from 'react'
import api from '../../api/client'
import { fmtD } from '../../utils/produzioneHelpers'
import SpostatoInV5 from '../../components/SpostatoInV5.jsx'
import { Badge, Loading, SectionTitle, StatoVuoto, Table, Td, Th } from '../../components/ui'

export const URL_IMPORT_PRODUZIONE_V5 = 'https://hotelos5.kmdimare-hub.com/m/produzione/import'

// Caricamento ed eliminazione passati a HotelOS v5 il 23/12/2026 (storia nel git log di questo file): qui resta lo
// storico in lettura
export default function TabImport() {
  const [storico, setStorico] = useState([])
  const [loadStor, setLoadStor] = useState(true)

  const caricaStorico = useCallback(async () => {
    try {
      const [rTest, rReali] = await Promise.all([
        api.get('/produzione/import/storico', { params: { is_test: true } }),
        api.get('/produzione/import/storico', { params: { is_test: false } }),
      ])
      setStorico([...rReali.data, ...rTest.data].sort((a, b) => (a.created_at < b.created_at ? 1 : -1)))
    } catch { /* lista di supporto sotto il rimando: errore non mostrato (vedi CLAUDE.md, catch silenziosi) */ }
    finally { setLoadStor(false) }
  }, [])

  useEffect(() => { caricaStorico() }, [caricaStorico])

  return (
    <div style={{ maxWidth: 860 }}>
      <SpostatoInV5 cosa="L'importazione di Statistiche Produzione" url={URL_IMPORT_PRODUZIONE_V5}
        dati="Report, analisi ed export" />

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
              <Th num>Righe valide</Th><Th num>Riassetto</Th><Th num>Escluse</Th>
            </tr>
          </thead>
          <tbody>
            {storico.map(imp => (
              <tr key={imp.id}>
                <Td muted>
                  {imp.created_at ? new Date(imp.created_at).toLocaleDateString('it-IT') : '—'}
                  {imp.is_test && <Badge tono="warn" style={{ marginLeft: 6 }}>TEST</Badge>}
                </Td>
                <Td style={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={imp.nome_file}>
                  {imp.nome_file || '—'}
                </Td>
                <Td style={{ whiteSpace: 'nowrap' }}>{fmtD(imp.data_da)} – {fmtD(imp.data_a)}</Td>
                <Td>{(imp.strutture_presenti || []).join(', ') || '—'}</Td>
                <Td num>{imp.n_righe_valide}</Td>
                <Td num>{imp.n_righe_riassetto}</Td>
                <Td num style={{ color: imp.n_righe_escluse > 0 ? 'var(--color-warning-text)' : 'var(--color-text-subtle)' }}>{imp.n_righe_escluse}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  )
}
