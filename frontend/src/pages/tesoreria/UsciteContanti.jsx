// Uscite di contante della Cassa (Corrispettivi) e il loro collegamento a fornitore e fatture (v4.43.0).
// Per quelle non collegate, la proposta di HotelOS (fornitore dal nome scritto nella nota, fatture di pari importo) si
// conferma con un clic. Usato in Tesoreria → Fornitori e in Corrispettivi → Cassa.
import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { formatData, formatEuro, mostraErrore } from '../../utils/format.js'
import { Badge, Button, Loading, Messaggio, StatoVuoto, Table, Td, Th, useAvvisi } from '../../components/ui'
import ModaleContanti from './ModaleContanti.jsx'

function Documenti({ documenti }) {
  if (!documenti?.length) return null
  return <span className="ui-text-muted"> · ft {documenti.map(d => d.numero || '—').join(', ')}</span>
}

export default function UsciteContanti({ puoModificare, soloDaCollegare = false, anno, onCambio }) {
  const [righe, setRighe] = useState(null)
  const [errore, setErrore] = useState(null)
  const [modale, setModale] = useState(null)
  const avvisi = useAvvisi()

  const carica = useCallback(() => {
    api.get('/tesoreria/contanti', { params: { anno: anno || undefined } }).then(r => setRighe(r.data))
      .catch(e => { setRighe([]); setErrore(mostraErrore(e)) })
  }, [anno])
  useEffect(() => { carica() }, [carica])

  const fatto = () => { setModale(null); carica(); onCambio?.() }

  async function conferma(r) {
    try {
      await api.put(`/tesoreria/contanti/${r.cassa_id}`, { piva: r.proposta.piva, chiavi: r.proposta.chiavi })
      avvisi.successo(`Collegata a ${r.proposta.fornitore}`)
      fatto()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  if (righe === null) return <Loading />
  const elenco = soloDaCollegare ? righe.filter(r => !r.collegamento) : righe
  return (
    <>
      {errore && <Messaggio onChiudi={() => setErrore(null)}>{errore}</Messaggio>}
      {elenco.length === 0 ? <StatoVuoto>{soloDaCollegare ? 'Tutte le uscite di contante sono collegate.' : 'Nessuna uscita di contante in Cassa.'}</StatoVuoto> : (
        <Table compact>
          <thead>
            <tr><Th>Data</Th><Th num>Importo</Th><Th>Nota in Cassa</Th><Th>Fornitore</Th><Th></Th></tr>
          </thead>
          <tbody>
            {elenco.map(r => (
              <tr key={r.cassa_id} className={r.collegamento ? 'ui-riga-ok' : undefined}>
                <Td style={{ whiteSpace: 'nowrap' }}>{formatData(r.data)}</Td>
                <Td num>{formatEuro(r.importo)}</Td>
                <Td muted>{r.nota || '—'}</Td>
                <Td>
                  {r.collegamento ? (
                    <>
                      {r.collegamento.fornitore}<Documenti documenti={r.collegamento.documenti} />
                      {r.collegamento.differenza != null && Math.abs(r.collegamento.differenza) >= 0.01 && (
                        <> <Badge tono="warn" title="Differenza tra il contante e le fatture collegate">diff. {formatEuro(r.collegamento.differenza)}</Badge></>
                      )}
                    </>
                  ) : r.proposta ? (
                    <>
                      <Badge tono="info">proposta</Badge> {r.proposta.fornitore}<Documenti documenti={r.proposta.documenti} />
                      {!r.proposta.chiavi.length && <span className="ui-text-muted"> · nessuna fattura di pari importo</span>}
                    </>
                  ) : <span className="ui-text-muted">non è un fornitore?</span>}
                </Td>
                <Td style={{ whiteSpace: 'nowrap' }}>
                  {puoModificare && r.proposta && !r.collegamento && (
                    <Button size="sm" onClick={() => conferma(r)}>Conferma</Button>
                  )}
                  {puoModificare && (
                    <Button size="sm" variant="secondary" style={{ marginLeft: 6 }}
                      onClick={() => setModale(r)}>{r.collegamento ? 'Modifica' : 'Collega…'}</Button>
                  )}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {modale && (
        <ModaleContanti cassaId={modale.cassa_id} data={modale.data} importo={modale.importo} nota={modale.nota}
          collegata={!!modale.collegamento}
          piva={modale.collegamento?.piva || modale.proposta?.piva}
          fornitore={modale.collegamento?.fornitore || modale.proposta?.fornitore}
          chiavi={modale.proposta?.chiavi}
          onChiudi={() => setModale(null)} onFatto={fatto} />
      )}
    </>
  )
}
