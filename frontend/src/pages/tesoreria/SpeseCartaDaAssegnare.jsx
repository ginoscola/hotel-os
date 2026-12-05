// Spese con carta da assegnare (v4.48.0): le spese degli estratti delle carte che HotelOS non ha attribuito a un
// fornitore, raggruppate per nome in carta. Per gruppo: «Assegna e ricorda il nome» (vale anche per le spese future con
// quel nome) o «Solo queste spese»; per singola spesa una scelta diversa. «Nessun fornitore (scontrino)» toglie la
// spesa dalla lista. Regole dell'attribuzione automatica in docs/moduli/tesoreria.md.
import { Fragment, useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import { Button, Loading, Select, StatoVuoto, Table, Td, Th, useAvvisi } from '../../components/ui'

const SCONTRINO = '__scontrino__'
const ETICHETTE = {
  importo: 'fattura di pari importo', nome: 'nome in carta imparato', nome_fornitore: 'nome del fornitore',
  manuale: 'scelte a mano', scontrino: 'scontrini senza fornitore', da_assegnare: 'da assegnare',
}

function SceltaFornitore({ value, onChange, proposte, fornitori, disabled }) {
  const proposti = new Set(proposte.map(p => p.piva))
  return (
    <Select value={value || ''} disabled={disabled} onChange={e => onChange(e.target.value)} style={{ maxWidth: 320 }}>
      <option value="">— scegli il fornitore —</option>
      <option value={SCONTRINO}>Nessun fornitore (scontrino)</option>
      {proposte.length > 0 && (
        <optgroup label="Nome simile">
          {proposte.map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
        </optgroup>
      )}
      <optgroup label="Tutti i fornitori">
        {fornitori.filter(f => !proposti.has(f.piva)).map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
      </optgroup>
    </Select>
  )
}

const pivaDi = scelta => (scelta === SCONTRINO ? null : scelta)

export default function SpeseCartaDaAssegnare({ puoModificare, onCambio }) {
  const [dati, setDati] = useState(null)
  const [scelte, setScelte] = useState({})          // per gruppo: nome_carta → piva | SCONTRINO
  const [sceltePerSpesa, setSceltePerSpesa] = useState({})
  const [aperti, setAperti] = useState({})
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()

  const carica = useCallback(() => {
    api.get('/tesoreria/carte/da-assegnare').then(r => setDati(r.data))
      .catch(e => { setDati({ gruppi: [], fornitori: [], riepilogo: {} }); avvisi.errore(mostraErrore(e)) })
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  async function esegui(fn, messaggio) {
    setLavoro(true)
    try { await fn(); avvisi.successo(messaggio); carica(); onCambio() } catch (e) { avvisi.errore(mostraErrore(e)) } finally { setLavoro(false) }
  }
  const nomeDi = scelta => (scelta === SCONTRINO ? 'nessun fornitore (scontrino)'
    : dati.fornitori.find(f => f.piva === scelta)?.nome || scelta)

  const ricordaNome = g => esegui(
    () => api.put('/tesoreria/carte/nomi', { nome_carta: g.nome_carta, piva: pivaDi(scelte[g.nome_carta]), descrizione: g.esempio }),
    `«${g.nome_carta}» → ${nomeDi(scelte[g.nome_carta])}: vale anche per le prossime spese con questo nome`)
  const soloQueste = g => esegui(
    () => api.put('/tesoreria/carte/spese/fornitore', { ids: g.spese.map(s => s.id), piva: pivaDi(scelte[g.nome_carta]) }),
    `${g.n} ${g.n === 1 ? 'spesa assegnata' : 'spese assegnate'} a ${nomeDi(scelte[g.nome_carta])}`)
  const assegnaSpesa = s => esegui(
    () => api.put(`/tesoreria/carte/spese/${s.id}/fornitore`, { piva: pivaDi(sceltePerSpesa[s.id]) }),
    `Spesa del ${formatData(s.data_operazione)} assegnata a ${nomeDi(sceltePerSpesa[s.id])}`)

  if (dati === null) return <Loading />
  const r = dati.riepilogo
  const automatiche = ['importo', 'nome', 'nome_fornitore'].reduce((t, k) => t + (r[k]?.n || 0), 0)
  return (
    <div>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        Spese degli estratti delle carte importati: {formatN(automatiche)} attribuite da sole
        {['importo', 'nome', 'nome_fornitore', 'manuale', 'scontrino'].filter(k => r[k]).map(k => ` · ${ETICHETTE[k]} ${formatN(r[k].n)}`).join('')}.
        {' '}«Assegna e ricorda il nome» vale anche per le spese future con lo stesso nome in carta (da evitare per i nomi
        generici come Amazon o Metro, dove il venditore cambia: lì «Solo queste spese»).
      </p>
      {dati.gruppi.length === 0 ? <StatoVuoto>Nessuna spesa con carta da assegnare.</StatoVuoto> : (
        <Table compact maxHeight="60vh">
          <thead>
            <tr><Th>Nome in carta</Th><Th>Carta</Th><Th num>Spese</Th><Th num>Totale</Th><Th>Di quale fornitore?</Th><Th></Th></tr>
          </thead>
          <tbody>
            {dati.gruppi.map(g => (
              <Fragment key={g.nome_carta}>
                <tr>
                  <Td title={g.esempio}>
                    <button type="button" className="ui-btn ui-btn-ghost ui-btn-sm"
                      onClick={() => setAperti(a => ({ ...a, [g.nome_carta]: !a[g.nome_carta] }))}>
                      {aperti[g.nome_carta] ? '▾' : '▸'} {g.nome_carta || g.esempio}
                    </button>
                  </Td>
                  <Td muted>{g.conti.join(', ')}</Td>
                  <Td num>{formatN(g.n)}</Td>
                  <Td num>{formatEuro(g.totale)}</Td>
                  <Td>
                    <SceltaFornitore value={scelte[g.nome_carta]} proposte={g.proposte} fornitori={dati.fornitori}
                      disabled={!puoModificare} onChange={v => setScelte(s => ({ ...s, [g.nome_carta]: v }))} />
                  </Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>
                    {puoModificare && (
                      <>
                        <Button size="sm" disabled={!scelte[g.nome_carta] || lavoro} onClick={() => ricordaNome(g)}
                          title="Tutte le spese con questo nome in carta, anche quelle future">Assegna e ricorda il nome</Button>
                        <Button size="sm" variant="secondary" style={{ marginLeft: 4 }} disabled={!scelte[g.nome_carta] || lavoro}
                          onClick={() => soloQueste(g)} title="Solo le spese di questo elenco: il nome non viene imparato">
                          Solo queste spese</Button>
                      </>
                    )}
                  </Td>
                </tr>
                {aperti[g.nome_carta] && g.spese.map(s => (
                  <tr key={s.id} className="ui-riga-attenuata">
                    <Td style={{ paddingLeft: 32, whiteSpace: 'nowrap' }}>{formatData(s.data_operazione)}</Td>
                    <Td muted>{s.conto_codice}{s.carta ? ` · ${s.carta}` : ''}</Td>
                    <Td></Td>
                    <Td num>{formatEuro(s.importo)}</Td>
                    <Td>
                      <div style={{ fontSize: 12, marginBottom: 4 }}>
                        {s.descrizione}{s.valuta ? ` (${s.importo_valuta?.toLocaleString('it-IT', { minimumFractionDigits: 2 })} ${s.valuta})` : ''}
                      </div>
                      <SceltaFornitore value={sceltePerSpesa[s.id]} proposte={g.proposte} fornitori={dati.fornitori}
                        disabled={!puoModificare} onChange={v => setSceltePerSpesa(x => ({ ...x, [s.id]: v }))} />
                    </Td>
                    <Td>
                      {puoModificare && <Button size="sm" variant="secondary" disabled={!sceltePerSpesa[s.id] || lavoro}
                        onClick={() => assegnaSpesa(s)}>Assegna questa</Button>}
                    </Td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  )
}
