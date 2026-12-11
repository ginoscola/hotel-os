// ISA (ex studi di settore, alberghi): rilevazione dati che lo studio chiede a fine stagione, un modulo per hotel
// (solo albergo: Mare Mosso e Buona Onda esclusi). Valori calcolati da Revenue, stagioni, camere, prenotazioni Welcome
// e versamenti della tassa in banca; ogni valore si può correggere a mano (viola). PDF del modulo per lo studio.
// Anagrafica del dichiarante in Admin → Cash Flow → Dati ISA.
import { Fragment, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { colors } from '../../styles/tokens.js'
import { formatData, formatEuro, formatN, leggiErroreBlob, mostraErrore } from '../../utils/format.js'
import {
  Badge, Button, Card, Input, Loading, Messaggio, NavAnno, SegmentedControl, Select, Table, Td, Th, useAvvisi,
} from '../../components/ui'
import { scarica } from '../usaliContabile/helpers.jsx'
import { Importo, STRUTTURE, causaleDi } from './helpers.jsx'

const LS_STRUTTURA = 'tesoreria_isa_struttura'
const GRUPPI = [
  { value: 'diretta', label: 'Diretta' }, { value: 'intermediata', label: 'Intermediata (agenzie)' },
  { value: 'vuoto_pieno', label: 'Vuoto per pieno' }, { value: 'allotment', label: 'Allotment' },
]
// Indicazioni dello studio, accanto alla voce
const NOTE = {
  presenze: 'Lo studio vuole il dato della tavola A (ISTAT), il più preciso possibile: inserirlo sotto per il confronto.',
  presenze_bambini: 'Solo sconti del 50% o più (30% e 40% non contano). 2 bambini per 7 notti = 14 presenze.',
  presenze_gratuite: 'Ospiti che non pagano il soggiorno.',
}

function testo(v, tipo) {
  if (v == null) return '—'
  if (tipo === 'euro') return formatEuro(v)
  if (tipo === 'perc') return `${v.toFixed(2).replace('.', ',')} %`   // il modulo vuole due decimali
  return formatN(v)
}

/** Campo che salva all'uscita o con Invio; vuoto = torna al calcolo. Valore a mano su voce calcolata = viola. */
function CampoValore({ voce, puoModificare, onSalva }) {
  const iniziale = voce.manuale ?? ''
  const [t, setT] = useState(String(iniziale))
  useEffect(() => { setT(String(voce.manuale ?? '')) }, [voce.manuale])
  if (!puoModificare) return <b>{testo(voce.valore, voce.tipo)}</b>

  const salva = () => {
    // «1.234,50» e «1234.5» valgono entrambi: con la virgola i punti sono separatori delle migliaia
    const grezzo = t.trim()
    const pulito = grezzo.includes(',') ? grezzo.replace(/\./g, '').replace(',', '.') : grezzo
    if (pulito === String(iniziale)) return
    if (pulito !== '' && (isNaN(Number(pulito)) || Number(pulito) < 0)) { setT(String(iniziale)); return }
    onSalva(pulito === '' ? null : Number(pulito))
  }
  const corretto = voce.auto && voce.manuale != null
  return (
    <Input value={t} inputMode="decimal" onChange={e => setT(e.target.value)} onBlur={salva}
      onKeyDown={e => e.key === 'Enter' && e.currentTarget.blur()}
      placeholder={voce.automatico != null ? String(voce.automatico).replace('.', ',') : 'da inserire'}
      title={corretto ? `Corretto a mano (calcolato: ${testo(voce.automatico, voce.tipo)}) — svuota per ripristinare` : undefined}
      style={{ width: 120, textAlign: 'right',
        ...(corretto ? { color: colors.accent, borderColor: colors.accent, background: colors.accentSoft } : {}) }} />
  )
}

function RigaVoce({ v, puoModificare, onSalva }) {
  return (
    <tr>
      <Td>
        {v.etichetta}
        {NOTE[v.codice] && <div className="ui-text-muted" style={{ fontSize: 12 }}>{NOTE[v.codice]}</div>}
      </Td>
      <Td num muted>{v.auto ? testo(v.automatico, v.tipo) : '—'}</Td>
      <Td num><CampoValore voce={v} puoModificare={puoModificare} onSalva={onSalva} /></Td>
      <Td num><b>{testo(v.valore, v.tipo)}</b></Td>
      <Td muted style={{ fontSize: 12, maxWidth: 360 }}>{v.fonte}</Td>
    </tr>
  )
}

function Origine({ o }) {
  if (o === 'causale') return <Badge tono="ok">dalla causale</Badge>
  if (o === 'a_mano') return <Badge tono="info">a mano</Badge>
  if (o === 'esclusa') return <Badge>altra stagione</Badge>
  return <Badge tono="warn">da assegnare</Badge>
}

export default function TabIsa({ permessi }) {
  const oggi = new Date()
  const [anno, setAnno] = useState(oggi.getMonth() >= 9 ? oggi.getFullYear() : oggi.getFullYear() - 1)
  const [struttura, setStruttura] = useState(() => {
    const v = localStorage.getItem(LS_STRUTTURA)
    return STRUTTURE.some(s => s.code === v) ? v : 'DPH'
  })
  const [dati, setDati] = useState(null)
  const [errore, setErrore] = useState(null)
  const [versione, setVersione] = useState(0)
  const [scaricando, setScaricando] = useState(false)
  const avvisi = useAvvisi()
  const puoModificare = permessi?.puo_modificare

  useEffect(() => {
    let annullato = false
    setErrore(null)
    api.get('/tesoreria/isa', { params: { anno, struttura } })
      .then(r => { if (!annullato) setDati(r.data) })
      .catch(e => { if (!annullato) { setDati(null); setErrore(mostraErrore(e)) } })
    return () => { annullato = true }
  }, [anno, struttura, versione])

  const cambiaStruttura = s => { setStruttura(s); localStorage.setItem(LS_STRUTTURA, s) }
  const ricarica = () => setVersione(v => v + 1)

  async function salvaValore(voce, valore) {
    try { setDati((await api.put('/tesoreria/isa/valore', { anno, struttura, voce, valore })).data) }
    catch (e) { avvisi.errore(mostraErrore(e)) }
  }
  async function assegna(id, scelta) {
    const corpo = scelta === 'auto' ? { automatico: true } : { struttura: scelta === 'esclusa' ? null : scelta }
    try { await api.put(`/tesoreria/isa/versamenti/${id}`, corpo); ricarica() } catch (e) { avvisi.errore(mostraErrore(e)) }
  }
  async function cambiaGruppo(chiave, gruppo) {
    try { await api.put('/tesoreria/isa/canali', { chiave, gruppo: gruppo || null }); ricarica() }
    catch (e) { avvisi.errore(mostraErrore(e)) }
  }
  async function pdf() {
    setScaricando(true)
    try { await scarica('/tesoreria/isa/pdf', { anno, struttura }, `ISA_${anno}_${struttura}.pdf`) }
    catch (e) { avvisi.errore(mostraErrore(await leggiErroreBlob(e))) }
    finally { setScaricando(false) }
  }

  const testata = (
    <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
      <NavAnno anno={anno} onChange={setAnno} />
      <SegmentedControl options={STRUTTURE.map(s => ({ value: s.code, label: s.nome }))} value={struttura}
        onChange={cambiaStruttura} />
      <Button onClick={pdf} disabled={!dati || scaricando}>{scaricando ? 'Preparo il PDF…' : 'Scarica PDF'}</Button>
    </div>
  )
  if (errore) return <>{testata}<Messaggio>{errore}</Messaggio></>
  if (!dati) return <>{testata}<Loading /></>

  const voci = dati.voci.filter(v => v.tipo !== 'perc')
  const vendite = dati.voci.filter(v => v.tipo === 'perc')
  const intestazione = (
    <thead><tr><Th>Voce</Th><Th num>Calcolato</Th><Th num>A mano</Th><Th num>Nel modulo</Th><Th>Da dove viene</Th></tr></thead>
  )
  const assegnato = v => (v.origine === 'esclusa' ? 'esclusa' : v.origine === 'a_mano' ? v.struttura : 'auto')

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {testata}
      <Messaggio tipo="info">
        Un modulo per hotel, solo albergo (Mare Mosso e Buona Onda esclusi). In grigio il valore calcolato: scrivi un
        numero per sostituirlo (<span style={{ color: colors.accent }}>viola</span>), svuota il campo per tornare al calcolo.
        {!dati.anagrafica_completa && <> Dati del dichiarante incompleti: Admin → Cash Flow → Dati ISA.</>}
      </Messaggio>
      {dati.avvisi.length > 0 && (
        <Messaggio tipo="warn">
          <ul style={{ margin: 0, paddingLeft: 18 }}>{dati.avvisi.map(a => <li key={a}>{a}</li>)}</ul>
        </Messaggio>
      )}

      <Card title={`${dati.nome} — dati ${anno}`}>
        <Table compact>
          {intestazione}
          <tbody>
            {voci.map(v => (
              <Fragment key={v.codice}>
                <RigaVoce v={v} puoModificare={puoModificare} onSalva={x => salvaValore(v.codice, x)} />
                {v.codice === 'presenze' && (
                  <tr className="ui-riga-dettaglio">
                    <Td>Presenze ISTAT (tavola A) — solo confronto, non va nel modulo</Td>
                    <Td num muted>—</Td>
                    <Td num>
                      <CampoValore voce={{ manuale: dati.istat.valore, valore: dati.istat.valore, tipo: 'intero', auto: false }}
                        puoModificare={puoModificare} onSalva={x => salvaValore('presenze_istat', x)} />
                    </Td>
                    <Td num colSpan={2} style={{ textAlign: 'left' }}>
                      {dati.istat.scostamento_pct != null && (
                        <Badge tono={Math.abs(dati.istat.scostamento_pct) > 1 ? 'warn' : 'ok'}>
                          gestionale {dati.istat.scostamento_pct > 0 ? '+' : ''}{String(dati.istat.scostamento_pct).replace('.', ',')} % sull'ISTAT
                        </Badge>
                      )}
                    </Td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </Table>
      </Card>

      <Card title="Vendite: % sui ricavi">
        <p className="ui-text-muted" style={{ marginBottom: 8 }}>
          Il modulo chiede la percentuale oppure l'importo: indichiamo la percentuale. Calcolata sulle prenotazioni
          Welcome non cancellate con arrivo nel {anno}, senza la tassa di soggiorno.
        </p>
        <Table compact>
          {intestazione}
          <tbody>
            {vendite.map(v => <RigaVoce key={v.codice} v={v} puoModificare={puoModificare} onSalva={x => salvaValore(v.codice, x)} />)}
          </tbody>
        </Table>
        <h4 style={{ margin: '16px 0 8px', fontSize: 14 }}>Canali di vendita</h4>
        <Table compact>
          <thead><tr><Th>Canale (Welcome)</Th><Th num>Prenotazioni</Th><Th num>Importo</Th><Th>Gruppo ISA</Th></tr></thead>
          <tbody>
            {dati.canali.map(c => (
              <tr key={c.chiave}>
                <Td>{c.canale}</Td>
                <Td num>{formatN(c.n)}</Td>
                <Td num>{formatEuro(c.importo)}</Td>
                <Td>
                  {puoModificare ? (
                    <Select value={c.gruppo || ''} onChange={e => cambiaGruppo(c.chiave, e.target.value)}>
                      <option value="">da classificare</option>
                      {GRUPPI.map(g => <option key={g.value} value={g.value}>{g.label}</option>)}
                    </Select>
                  ) : (GRUPPI.find(g => g.value === c.gruppo)?.label || 'da classificare')}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="ui-text-muted" style={{ marginTop: 6, fontSize: 12 }}>Il gruppo di un canale vale per tutti gli hotel e tutti gli anni.</p>
      </Card>

      <Card title="Tassa di soggiorno: versamenti della stagione">
        <p className="ui-text-muted" style={{ marginBottom: 8 }}>
          Per competenza della stagione {anno}: versamenti al Comune dal 1° aprile {anno} al 31 marzo {anno + 1}. La
          struttura si legge dalla causale; dove la banca non la scrive va scelta qui (vale per tutti gli hotel).
          {dati.tassa_incassata != null && <> Incassata dai clienti nel {anno} per questo hotel (Corrispettivi): <b>{formatEuro(dati.tassa_incassata)}</b>.</>}
        </p>
        {dati.versamenti.length === 0 ? <p className="ui-text-muted">Nessun versamento della tassa di soggiorno nel periodo.</p> : (
          <Table compact>
            <thead><tr><Th>Data</Th><Th num>Importo</Th><Th>Causale</Th><Th>Hotel</Th><Th></Th></tr></thead>
            <tbody>
              {dati.versamenti.map(v => (
                <tr key={v.id} className={v.struttura === struttura ? 'ui-riga-evidenza' : undefined}>
                  <Td>{formatData(v.data)}</Td>
                  <Td num><Importo v={v.importo} /></Td>
                  <Td style={{ maxWidth: 380 }}>{causaleDi(v)}</Td>
                  <Td>
                    {puoModificare ? (
                      <Select value={assegnato(v)} onChange={e => assegna(v.id, e.target.value)}>
                        <option value="auto">{v.origine === 'da_assegnare' ? '— scegli —' : 'automatico (dalla causale)'}</option>
                        {STRUTTURE.map(s => <option key={s.code} value={s.code}>{s.nome}</option>)}
                        <option value="esclusa">Altra stagione (escluso)</option>
                      </Select>
                    ) : (STRUTTURE.find(s => s.code === v.struttura)?.nome || '—')}
                  </Td>
                  <Td><Origine o={v.origine} /></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  )
}
