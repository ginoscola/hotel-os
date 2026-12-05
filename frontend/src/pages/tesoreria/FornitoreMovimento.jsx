// Fornitore di un movimento in banca nell'estratto conto dei fornitori (v4.49.0), nel dettaglio dei Movimenti: a chi è
// attribuito oggi e come, fornitori proposti per importo (fattura, o nota di credito per le entrate, di pari importo nei
// mesi vicini), scelta a mano. Serve per gli assegni (la banca non riporta il beneficiario) e per gli assegni versati
// dei fornitori (rimborso di una nota di credito). La scelta vale subito, indipendente da «Salva».
import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { mostraErrore } from '../../utils/format.js'
import { Button, Loading, Select, useAvvisi } from '../../components/ui'

const NESSUNO = '__nessuno__'

export default function FornitoreMovimento({ movimentoId, puoModificare }) {
  const [d, setD] = useState(null)
  const [scelta, setScelta] = useState('')
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()

  const carica = useCallback(() => {
    api.get(`/tesoreria/fornitori/movimenti/${movimentoId}`)
      .then(r => { setD(r.data); setScelta(r.data.proposte.length === 1 ? r.data.proposte[0].piva : '') })   // preselezione solo se certa
      .catch(e => avvisi.errore(mostraErrore(e)))
  }, [movimentoId, avvisi])
  useEffect(() => { carica() }, [carica])

  async function esegui(fn, messaggio) {
    setLavoro(true)
    try { await fn(); avvisi.successo(messaggio); carica() } catch (e) { avvisi.errore(mostraErrore(e)) } finally { setLavoro(false) }
  }
  const assegna = () => esegui(
    () => api.put(`/tesoreria/fornitori/movimenti/${movimentoId}`, { piva: scelta === NESSUNO ? null : scelta }),
    scelta === NESSUNO ? 'Il movimento non è di nessun fornitore' : 'Movimento assegnato al fornitore')
  const automatico = () => esegui(() => api.delete(`/tesoreria/fornitori/movimenti/${movimentoId}`),
    "Torna all'assegnazione automatica")

  if (!d) return <Loading />
  const proposti = new Set(d.proposte.map(p => p.piva))
  const stato = d.attuale
    ? <><strong>{d.attuale.nome}</strong> <span className="ui-text-muted">· {d.attuale.come}</span></>
    : d.nessuno ? <span className="ui-text-muted">di nessun fornitore (scelto a mano)</span>
      : d.ambiguo_tra.length ? <span className="ui-text-muted">nome simile a {d.ambiguo_tra.map(f => f.nome).join(', ')}: da scegliere</span>
        : <span className="ui-text-muted">nessuno</span>
  return (
    <div style={{ borderTop: '1px solid var(--color-border)', marginTop: 12, paddingTop: 12 }}>
      <div className="ui-section-title" style={{ marginBottom: 6 }}>Fornitore nell'estratto conto</div>
      <div style={{ marginBottom: 8 }}>Oggi: {stato}</div>
      {d.proposte.length > 0 && (
        <div className="ui-text-muted" style={{ marginBottom: 8 }}>
          Stesso importo: {d.proposte.map(p => `${p.nome} (${p.motivo})`).join(' · ')}
        </div>
      )}
      {puoModificare && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <Select value={scelta} onChange={e => setScelta(e.target.value)} style={{ maxWidth: 360 }}>
            <option value="">— scegli il fornitore —</option>
            {d.proposte.length > 0 && (
              <optgroup label={d.entrata ? 'Nota di credito di pari importo' : 'Fattura di pari importo'}>
                {d.proposte.map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
              </optgroup>
            )}
            <optgroup label="Tutti i fornitori">
              {d.fornitori.filter(f => !proposti.has(f.piva)).map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
            </optgroup>
            <option value={NESSUNO}>Nessun fornitore</option>
          </Select>
          <Button size="sm" disabled={!scelta || lavoro} onClick={assegna}>Assegna</Button>
          {d.manuale && <Button size="sm" variant="ghost" disabled={lavoro} onClick={automatico}>Automatico</Button>}
        </div>
      )}
    </div>
  )
}
