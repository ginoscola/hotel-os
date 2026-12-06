// Estratti conto dei fornitori (v4.43.0). Ricostruiti da fatture elettroniche (SDI) e pagamenti (banca, contanti dalla
// Cassa, pagate a mano, carta): fattura in Avere, pagamenti/note di credito/quote non dovute in Dare, saldo = debito.
// Elenco con ricerca → estratto del fornitore per uno o più anni, con note automatiche (cose da verificare) e manuali,
// codice conto dello studio, pagamenti da collegare (nome in banca da imparare, pagamenti ambigui), export.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import api from '../../api/client.js'
import { ExportMenu } from '../../components/ExportMenu.jsx'
import { colors } from '../../styles/tokens.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import { isAdmin } from '../../utils/auth.js'
import {
  Badge, Button, Card, Checkbox, Field, Input, KpiTile, Loading, Messaggio, Modal, SegmentedControl, SezioneApribile,
  Select, StatoVuoto, Table, Td, Textarea, Th, ThOrdinabile, useAvvisi, useConferma,
} from '../../components/ui'
import { queryString } from './helpers.jsx'
import ModaleContanti from './ModaleContanti.jsx'
import SpeseCartaDaAssegnare from './SpeseCartaDaAssegnare.jsx'
import UsciteContanti from './UsciteContanti.jsx'
import VistaFattura from './VistaFattura.jsx'

const TIPI_DOCUMENTO = ['fattura', 'nota_credito', 'non_dovuto']   // righe con il documento SDI da aprire
const NON_COLLEGATO = 'Non collegato a fatture'                     // nota del backend sulle uscite di contante libere
const LINK = { background: 'none', border: 0, padding: 0, font: 'inherit', color: colors.primary, cursor: 'pointer', textAlign: 'left' }

const FILTRI = [
  { value: 'tutti', label: 'Tutti' },
  { value: 'aperti', label: 'Con saldo' },
  { value: 'avere', label: 'Con saldo avere' },   // saldo > 0: da pagare
  { value: 'dare', label: 'Con saldo dare' },     // saldo < 0: pagato in anticipo
  { value: 'note', label: 'Con note' },
]
const FILTRO_SALDO = {
  aperti: s => Math.abs(s) >= 0.01,
  avere: s => s >= 0.01,
  dare: s => s <= -0.01,
}

// ── Elenco ─────────────────────────────────────────────────────────────────────

function PagamentiDaAssegnare({ puoModificare, onCambio }) {
  const [dati, setDati] = useState(null)
  const [scelte, setScelte] = useState({})
  const avvisi = useAvvisi()
  const carica = useCallback(() => {
    api.get('/tesoreria/fornitori/da-assegnare').then(r => setDati(r.data))
      .catch(e => { setDati({ righe: [], fornitori: [] }); avvisi.errore(mostraErrore(e)) })
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  async function assegna(r) {
    const piva = scelte[r.movimento_id]
    try {
      await api.put(`/tesoreria/fornitori/movimenti/${r.movimento_id}`, { piva: piva === 'nessuno' ? null : piva })
      avvisi.successo('Pagamento assegnato')
      carica()
      onCambio()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  if (dati === null) return <Loading />
  if (!dati.righe.length) return <StatoVuoto>Nessun pagamento da assegnare.</StatoVuoto>
  return (
    <Table compact maxHeight="45vh">
      <thead><tr><Th>Data</Th><Th num>Importo</Th><Th>In banca</Th><Th>Di quale fornitore?</Th><Th></Th></tr></thead>
      <tbody>
        {dati.righe.map(r => {
          const assegno = r.tipo === 'assegno'
          const amazon = r.tipo === 'amazon'
          const libero = assegno || amazon      // nessun nome utile in banca: proposte per importo + tutti i fornitori
          const proposti = new Set(r.fornitori.map(f => f.piva))
          return (
          <tr key={r.movimento_id}>
            <Td style={{ whiteSpace: 'nowrap' }}>{formatData(r.data)}</Td>
            <Td num>{formatEuro(r.importo)}</Td>
            <Td title={r.descrizione}>
              {assegno ? <>Assegno <span className="ui-text-muted">· la banca non riporta il beneficiario</span></>
                : amazon ? <>Acquisto Amazon <span className="ui-text-muted">· venditore esterno da scegliere</span></>
                  : r.controparte}
              {libero && r.fornitori.length > 0 && (
                <div className="ui-text-muted" style={{ fontSize: 12 }}>
                  Stesso importo: {r.fornitori.map(f => `${f.nome} (${f.motivo})`).join(' · ')}
                </div>
              )}
            </Td>
            <Td>
              <Select value={scelte[r.movimento_id] || ''} disabled={!puoModificare} style={{ maxWidth: 340 }}
                onChange={e => setScelte(s => ({ ...s, [r.movimento_id]: e.target.value }))}>
                <option value="">— scegli —</option>
                {r.fornitori.length > 0 && (
                  <optgroup label={libero ? 'Fattura di pari importo' : 'Nome simile'}>
                    {r.fornitori.map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
                  </optgroup>
                )}
                {libero && (
                  <optgroup label="Tutti i fornitori">
                    {dati.fornitori.filter(f => !proposti.has(f.piva)).map(f => <option key={f.piva} value={f.piva}>{f.nome}</option>)}
                  </optgroup>
                )}
                <option value="nessuno">{libero ? 'Nessun fornitore' : 'Nessuno di questi'}</option>
              </Select>
            </Td>
            <Td>{puoModificare && <Button size="sm" disabled={!scelte[r.movimento_id]} onClick={() => assegna(r)}>Assegna</Button>}</Td>
          </tr>
          )
        })}
      </tbody>
    </Table>
  )
}

const VISTA_INIZIALE = {
  testo: '', filtro: 'tutti', ordine: { campo: 'nome', dir: 'asc' },
  aperte: { assegnare: false, carte: false, contanti: false },
}

// vista (ricerca, filtro, ordinamento, sezioni aperte) tenuta da TabFornitori: tornando da un estratto con ← resta com'era
function Elenco({ dati, onApri, permessi, onCambio, vista, setVista }) {
  const { testo, filtro, ordine, aperte } = vista
  const imposta = campo => valore => setVista(v => ({ ...v, [campo]: typeof valore === 'function' ? valore(v[campo]) : valore }))
  const setTesto = imposta('testo'), setFiltro = imposta('filtro'), setOrdine = imposta('ordine'), setAperte = imposta('aperte')
  const ordina = campo => setOrdine(o => ({ campo, dir: o.campo === campo && o.dir === 'asc' ? 'desc' : 'asc' }))
  const elenco = useMemo(() => {
    const t = testo.trim().toLowerCase()
    const sel = dati.fornitori.filter(f => (!t || f.nome.toLowerCase().includes(t) || f.piva.includes(t)
      || (f.codice_conto || '').includes(t))
      && (!FILTRO_SALDO[filtro] || FILTRO_SALDO[filtro](f.saldo)) && (filtro !== 'note' || f.n_note > 0))
    const segno = ordine.dir === 'asc' ? 1 : -1
    return [...sel].sort((a, b) => {
      const x = a[ordine.campo], y = b[ordine.campo]
      return segno * (typeof x === 'string' ? x.localeCompare(y || '') : (x || 0) - (y || 0))
    })
  }, [dati, testo, filtro, ordine])
  const th = (campo, label, num) => (
    <ThOrdinabile campo={campo} ordinaPer={ordine.campo} direzione={ordine.dir} onOrdina={ordina} num={num}>{label}</ThOrdinabile>
  )

  return (
    <>
      <SezioneApribile titolo={`Pagamenti da assegnare (${formatN(dati.n_da_assegnare)})`}
        nota="pagamenti in banca con un nome simile a più fornitori, assegni emessi senza fornitore e acquisti Amazon senza venditore"
        aperta={aperte.assegnare} onToggle={() => setAperte(a => ({ ...a, assegnare: !a.assegnare }))}>
        <PagamentiDaAssegnare puoModificare={permessi.puo_modificare} onCambio={onCambio} />
      </SezioneApribile>
      <SezioneApribile titolo={`Spese con carta da assegnare (${formatN(dati.n_carte_da_assegnare ?? 0)})`}
        nota="spese degli estratti delle carte senza fornitore"
        aperta={aperte.carte} onToggle={() => setAperte(a => ({ ...a, carte: !a.carte }))}>
        <SpeseCartaDaAssegnare puoModificare={permessi.puo_modificare} onCambio={onCambio} />
      </SezioneApribile>
      <SezioneApribile titolo="Pagamenti in contanti (Cassa)" nota="uscite di contante di Corrispettivi → Cassa e i loro fornitori"
        aperta={aperte.contanti} onToggle={() => setAperte(a => ({ ...a, contanti: !a.contanti }))}>
        <UsciteContanti puoModificare={permessi.puo_modificare} onCambio={onCambio} />
      </SezioneApribile>
      <Card title={`Fornitori — ${formatN(elenco.length)}`}
        actions={<div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <SegmentedControl options={FILTRI} value={filtro} onChange={setFiltro} />
          <Input value={testo} placeholder="Nome, P.IVA o conto" onChange={e => setTesto(e.target.value)} />
        </div>}>
        <Table compact maxHeight="65vh">
          <thead>
            <tr>
              {th('nome', 'Fornitore')}{th('codice_conto', 'Conto')}{th('n_fatture', 'Fatture', true)}
              {th('avere', 'Avere', true)}{th('dare', 'Dare', true)}{th('saldo', 'Saldo', true)}
              {th('ultima_data', 'Ultimo movimento')}{th('n_note', 'Note', true)}
            </tr>
          </thead>
          <tbody>
            {elenco.map(f => (
              <tr key={f.piva} className={Math.abs(f.saldo) < 0.01 ? 'ui-riga-attenuata' : undefined}>
                <Td>
                  <button type="button" className="ui-btn ui-btn-ghost ui-btn-sm" onClick={() => onApri(f.piva)}>{f.nome}</button>
                </Td>
                <Td muted>{f.codice_conto || '—'}</Td>
                <Td num>{formatN(f.n_fatture)}</Td>
                <Td num>{formatEuro(f.avere)}</Td>
                <Td num>{formatEuro(f.dare)}</Td>
                <Td num tot style={f.saldo < -0.01 ? { color: colors.info } : undefined}>{formatEuro(f.saldo)}</Td>
                <Td muted>{formatData(f.ultima_data)}</Td>
                <Td num>{f.n_note ? <Badge tono="warn">{f.n_note}</Badge> : '—'}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="ui-text-muted" style={{ marginTop: 8 }}>
          Saldo = fatture − pagamenti, note di credito e quote non dovute: positivo = da pagare, negativo = pagato in
          anticipo (o fatture prima del 2025, non presenti). In grigio i fornitori a saldo zero. Dati da gennaio 2025.
        </p>
      </Card>
    </>
  )
}

// ── Estratto di un fornitore ───────────────────────────────────────────────────

function ModaleNota({ riga, piva, onChiudi, onFatto }) {
  const [nota, setNota] = useState(riga.nota_manuale || '')
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()
  async function salva() {
    setLavoro(true)
    try {
      await api.put('/tesoreria/fornitori/note', { chiave: riga.chiave, piva, nota })
      onFatto()
    } catch (e) { avvisi.errore(mostraErrore(e)); setLavoro(false) }
  }
  return (
    <Modal titolo="Nota sulla riga" onChiudi={onChiudi} larghezza={520}
      footer={<>
        <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
        <Button onClick={salva} disabled={lavoro}>{nota.trim() ? 'Salva' : 'Togli la nota'}</Button>
      </>}>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>{formatData(riga.data)} · {riga.descrizione}</p>
      <Textarea rows={4} value={nota} style={{ width: '100%' }} autoFocus onChange={e => setNota(e.target.value)} />
    </Modal>
  )
}

// «Non sono suoi» sui pagamenti proposti per somiglianza di nome: di nessun fornitore e, se scelta, la categoria
// (es. «Restituzioni a clienti» per caparre e conti resi)
function ModaleNonSuoi({ gruppo, piva, fornitore, onChiudi, onFatto }) {
  const [categorie, setCategorie] = useState([])
  const [categoria, setCategoria] = useState('')
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()
  useEffect(() => {
    api.get('/tesoreria/categorie')
      .then(r => setCategorie(r.data.filter(c => c.tipo === 'uscita' && c.attivo !== false)))
      .catch(e => avvisi.errore(mostraErrore(e)))
  }, [avvisi])
  async function salva() {
    setLavoro(true)
    try {
      await api.post(`/tesoreria/fornitori/${encodeURIComponent(piva)}/non-suoi`,
        { movimenti: gruppo.movimenti, categoria_id: categoria ? Number(categoria) : null })
      avvisi.successo(`${gruppo.n} pagamenti tolti da ${fornitore}`)
      onFatto()
    } catch (e) { avvisi.errore(mostraErrore(e)); setLavoro(false) }
  }
  return (
    <Modal titolo={`«${gruppo.controparte}» non è ${fornitore}`} onChiudi={onChiudi} larghezza={520}
      footer={<>
        <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
        <Button onClick={salva} disabled={lavoro}>Non sono suoi</Button>
      </>}>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        {formatN(gruppo.n)} pagamenti per {formatEuro(gruppo.importo)} ({formatData(gruppo.dal)}
        {gruppo.al !== gruppo.dal ? ` – ${formatData(gruppo.al)}` : ''}): diventano di nessun fornitore e non vengono
        più proposti in nessun estratto.
      </p>
      <Field label="Cosa sono? (facoltativo, cambia la categoria del movimento)">
        <Select value={categoria} onChange={e => setCategoria(e.target.value)} style={{ width: '100%' }}>
          <option value="">— lascia la categoria attuale —</option>
          {categorie.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
        </Select>
      </Field>
    </Modal>
  )
}

function CodiceConto({ e, puoModificare, onFatto }) {
  const [modifica, setModifica] = useState(false)
  const [codice, setCodice] = useState(e.codice_conto || '')
  const avvisi = useAvvisi()
  async function salva() {
    try {
      await api.put(`/tesoreria/fornitori/${e.piva}/codice-conto`, { codice })
      setModifica(false)
      onFatto()
    } catch (err) { avvisi.errore(mostraErrore(err)) }
  }
  if (modifica) {
    return (
      <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
        <Input value={codice} placeholder="601.xxxxx" style={{ width: 120 }} onChange={ev => setCodice(ev.target.value)} />
        <Button size="sm" onClick={salva}>Salva</Button>
        <Button size="sm" variant="ghost" onClick={() => setModifica(false)}>Annulla</Button>
      </span>
    )
  }
  return (
    <span>
      Conto <strong>{e.codice_conto || 'non indicato'}</strong>
      {puoModificare && <Button size="sm" variant="ghost" onClick={() => setModifica(true)} style={{ marginLeft: 4 }}>
        {e.codice_conto ? 'Cambia' : 'Inserisci'}</Button>}
    </span>
  )
}

function NoteRiga({ r }) {
  return (
    <>
      {r.note.map(n => <div key={n} style={{ color: 'var(--color-warning-text)' }}>{n}</div>)}
      {r.nota_manuale && <div style={{ fontStyle: 'italic' }}>{r.nota_manuale}</div>}
    </>
  )
}

const LS_CHECK = 'tesoreria_estratto_check'      // modalità Check: preferenza dell'utente
const BARRATA = { textDecoration: 'line-through' }

// spunta della modalità Check: barrata in automatico (pareggio) o a mano; cliccando si inverte e resta salvata
function SpuntaCheck({ r, puoModificare, onCheck }) {
  if (!r.check) return null
  const c = r.check
  const titolo = c.barrata ? `Barrata: ${c.regola || 'pareggio'}${c.gruppo ? ` (gruppo ${c.gruppo})` : ''}` : 'Da mettere a posto'
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }} title={titolo}>
      <input type="checkbox" checked={c.barrata} disabled={!puoModificare} onChange={ev => onCheck(r, ev.target.checked)} />
      {c.manuale && puoModificare && (
        <button type="button" style={{ ...LINK, fontSize: 12 }} onClick={() => onCheck(r, null)}
          title="Torna al pareggio automatico">auto</button>
      )}
    </span>
  )
}

function TabellaAnno({ b, puoModificare, onNota, onTogli, onAutomatico, onContanti, onScontrino, onVedi, check, nascondiBarrate, onCheck }) {
  const righe = check && nascondiBarrate ? b.righe.filter(r => !r.check?.barrata) : b.righe
  const colonne = check ? 1 : 0
  return (
    <Table compact>
      <thead>
        <tr>{check && <Th title="Barrata = pareggiata con altre righe">Check</Th>}<Th>Data</Th><Th>Descrizione</Th><Th num>Dare</Th><Th num>Avere</Th><Th num tot>Saldo</Th><Th>Note</Th>{puoModificare && <Th></Th>}</tr>
      </thead>
      <tbody>
        <tr className="ui-riga-subtotale">
          {colonne > 0 && <Td></Td>}<Td>{formatData(`${b.anno}-01-01`)}</Td><Td>Saldo iniziale {b.anno}</Td><Td num></Td><Td num></Td>
          <Td num tot>{formatEuro(b.saldo_iniziale)}</Td><Td></Td>{puoModificare && <Td></Td>}
        </tr>
        {righe.map(r => (
          <tr key={r.chiave} style={check && r.check?.barrata ? BARRATA : undefined}
            className={check && r.check?.barrata ? 'ui-riga-attenuata'
              : r.tipo === 'apertura' ? 'ui-riga-subtotale'
                : r.prima_apertura || ['non_dovuto', 'chiusura'].includes(r.tipo) ? 'ui-riga-attenuata'
                  : r.note.length || (check && r.check) ? 'ui-riga-avviso' : undefined}>
            {colonne > 0 && <Td><SpuntaCheck r={r} puoModificare={puoModificare} onCheck={onCheck} /></Td>}
            <Td style={{ whiteSpace: 'nowrap' }}>{formatData(r.data)}</Td>
            <Td>
              {r.fattura_id && TIPI_DOCUMENTO.includes(r.tipo) ? (
                <button type="button" style={LINK} onClick={() => onVedi(r.fattura_id)}
                  title="Apri la fattura (PDF allegato o XML)">📄 {r.descrizione}</button>
              ) : r.descrizione}
              {r.collegato_con && <span className="ui-text-muted"> · collegato per {r.collegato_con}</span>}
            </Td>
            <Td num>{r.dare ? formatEuro(r.dare) : ''}</Td>
            <Td num>{r.avere ? formatEuro(r.avere) : ''}</Td>
            <Td num tot>{formatEuro(r.saldo)}</Td>
            <Td style={{ fontSize: 12 }}><NoteRiga r={r} /></Td>
            {puoModificare && (
              <Td style={{ whiteSpace: 'nowrap' }}>
                {!['non_dovuto', 'chiusura'].includes(r.tipo) && <Button size="sm" variant="ghost" onClick={() => onNota(r)}>Nota</Button>}
                {['banca', 'entrata'].includes(r.tipo) && (
                  <Button size="sm" variant="danger-soft" style={{ marginLeft: 4 }} onClick={() => onTogli(r)}
                    title="Questo pagamento non è di questo fornitore: toglilo dall'estratto">Non è suo</Button>
                )}
                {['banca', 'entrata'].includes(r.tipo) && r.collegato_con === 'scelto a mano' && (
                  <Button size="sm" variant="ghost" onClick={() => onAutomatico(r)}>Automatico</Button>
                )}
                {r.spesa_id && (
                  <Button size="sm" variant="danger-soft" style={{ marginLeft: 4 }} onClick={() => onTogli(r)}
                    title="Questa spesa con carta non è di questo fornitore: torna tra le spese con carta da assegnare">Non è suo</Button>
                )}
                {r.spesa_id && r.collegato_con === 'carta: scelto a mano' && (
                  <Button size="sm" variant="ghost" onClick={() => onAutomatico(r)}>Automatico</Button>
                )}
                {check && ((r.spesa_id && r.dare > 0) || (r.tipo === 'contanti' && r.chiave.startsWith('C:')
                  && (r.con_scontrino || r.note.includes(NON_COLLEGATO)))) ? (
                    <Button size="sm" variant="ghost" onClick={() => onScontrino(r, !r.con_scontrino)}
                      title={r.con_scontrino ? 'Torna ad aspettare la fattura elettronica'
                        : 'Pagato con scontrino, nessuna fattura elettronica: una riga in Avere pareggia il pagamento'}>
                      {r.con_scontrino ? 'Annulla scontrino' : 'Scontrino'}
                    </Button>
                  ) : null}
                {r.tipo === 'contanti' && r.chiave.startsWith('C:') && !r.con_scontrino && <Button size="sm" variant="ghost" onClick={() => onContanti(r)}>Fatture…</Button>}
              </Td>
            )}
          </tr>
        ))}
        <tr className="ui-riga-totale">
          {colonne > 0 && <Td></Td>}<Td></Td><Td>Totali {b.anno}</Td><Td num>{formatEuro(b.dare)}</Td><Td num>{formatEuro(b.avere)}</Td>
          <Td num tot>{formatEuro(b.saldo_finale)}</Td><Td></Td>{puoModificare && <Td></Td>}
        </tr>
      </tbody>
    </Table>
  )
}

function Estratto({ piva, permessi, onIndietro, onTutti }) {
  const [anni, setAnni] = useState(null)        // null = quelli proposti dal server (ultimo anno)
  const [e, setE] = useState(null)
  const [errore, setErrore] = useState(null)
  const [nota, setNota] = useState(null)
  const [contanti, setContanti] = useState(null)
  const [nonSuoi, setNonSuoi] = useState(null)   // gruppo di "Pagamenti forse di questo fornitore"
  const [check, setCheck] = useState(() => {
    try { return localStorage.getItem(LS_CHECK) === '1' } catch { return false }   // preferenza non leggibile: spenta
  })
  const [nascondiBarrate, setNascondiBarrate] = useState(false)
  const cambiaCheck = on => {
    setCheck(on)
    try { localStorage.setItem(LS_CHECK, on ? '1' : '0') } catch { /* preferenza non salvata */ }
  }
  const [vedi, setVedi] = useState(null)       // id della fattura aperta
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const puoModificare = permessi.puo_modificare

  const carica = useCallback(() => {
    api.get(`/tesoreria/fornitori/${encodeURIComponent(piva)}/estratto`, { params: { anni: anni ? anni.join(',') : undefined } })
      .then(r => { setE(r.data); if (!anni) setAnni(r.data.anni.map(b => b.anno)) })
      .catch(err => setErrore(mostraErrore(err)))
  }, [piva, anni])
  useEffect(() => { carica() }, [carica])

  const cambiaAnno = (anno, on) => setAnni(a => {
    const n = on ? [...new Set([...(a || []), anno])] : (a || []).filter(x => x !== anno)
    return n.length ? n.sort() : a          // almeno un anno
  })

  async function azione(fn, messaggio) {
    try { await fn(); if (messaggio) avvisi.successo(messaggio); carica() } catch (err) { avvisi.errore(mostraErrore(err)) }
  }
  const imparaNome = g => azione(() => api.post(`/tesoreria/fornitori/${encodeURIComponent(piva)}/nome-banca`, { nome_banca: g.nome_banca }),
    `${g.n} pagamenti collegati: il nome "${g.controparte}" è imparato`)
  const assegnaQui = m => azione(() => api.put(`/tesoreria/fornitori/movimenti/${m.movimento_id}`, { piva }), 'Pagamento assegnato')
  const togli = async r => {
    if (r.spesa_id) {
      if (!await conferma({
        titolo: `Togliere la spesa con carta da ${e.nome}?`,
        messaggio: `La spesa del ${formatData(r.data)} di ${formatEuro(r.dare || r.avere)} (${r.descrizione}) non sarà più `
          + 'attribuita a questo fornitore e sparirà dal suo estratto conto: torna in Fornitori → «Spese con carta da '
          + 'assegnare», dove scegliere il fornitore giusto. Se pagava una fattura, quella torna da pagare.',
        confermaLabel: 'Sì, non è suo', pericolo: true,
      })) return
      return azione(() => api.put(`/tesoreria/carte/spese/${r.spesa_id}/fornitore`, { da_assegnare: true }),
        'Spesa tolta: ora è tra le spese con carta da assegnare')
    }
    const cosa = r.tipo === 'entrata' ? 'Il rimborso' : 'Il pagamento'
    if (!await conferma({
      titolo: `Togliere ${cosa.toLowerCase()} da ${e.nome}?`,
      messaggio: `${cosa} del ${formatData(r.data)} di ${formatEuro(r.dare || r.avere)} (${r.descrizione}) non sarà più attribuito `
        + `a questo fornitore e sparirà dal suo estratto conto. La scelta resta anche dopo nuovi import; non viene `
        + `spostato a un altro fornitore (per farlo usa «È suo» nel suo estratto).`,
      confermaLabel: 'Sì, non è suo', pericolo: true,
    })) return
    azione(() => api.put(`/tesoreria/fornitori/movimenti/${r.movimento_id}`, { piva: null }), 'Pagamento tolto')
  }
  const chiusura = (anno, chiusa) => azione(() => api.put(`/tesoreria/fornitori/${encodeURIComponent(piva)}/chiusura/${anno}`, { chiusa }),
    chiusa ? `${anno}: il saldo degli anni precedenti è considerato chiuso` : `${anno}: torna il saldo degli anni precedenti`)
  const automatico = r => azione(() => api.delete(r.spesa_id ? `/tesoreria/carte/spese/${r.spesa_id}/fornitore`
    : `/tesoreria/fornitori/movimenti/${r.movimento_id}`), 'Torna all\'assegnazione automatica')
  const scontrino = (r, si) => azione(() => (r.spesa_id
    ? api.put(`/tesoreria/carte/spese/${r.spesa_id}/scontrino`, { scontrino: si })
    : api.put(`/tesoreria/contanti/${r.chiave.slice(2)}/scontrino`, { scontrino: si })),
  si ? 'Segnato come scontrino: nessuna fattura attesa' : 'Scontrino tolto: si aspetta la fattura')
  const salvaCheck = (r, barrata) => azione(() => api.put(`/tesoreria/fornitori/${encodeURIComponent(piva)}/check`,
    { chiave: r.chiave, barrata }))

  const navigazione = (
    <div style={{ display: 'flex', gap: 8 }}>
      <Button variant="ghost" onClick={onIndietro} title="Torna alla pagina di prima (ricerca e filtri come li avevi lasciati)">←</Button>
      <Button variant="ghost" onClick={onTutti} title="Elenco completo dei fornitori, senza ricerca né filtri">Tutti i fornitori</Button>
    </div>
  )
  if (errore) return <>{navigazione}<Messaggio>{errore}</Messaggio></>
  if (!e) return <Loading />
  const urlExport = `/tesoreria/fornitori/${encodeURIComponent(piva)}/estratto/export?${queryString({ anni: (anni || []).join(',') })}`

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {navigazione}
      <Card title={e.nome} actions={<div style={{ display: 'flex', gap: 8 }}>
        {puoModificare && isAdmin() && <Button size="sm" variant="secondary" onClick={() => setContanti({})}>Pagata in contanti</Button>}
        <ExportMenu nome={`estratto_conto_${e.piva}`} url={urlExport} />
      </div>}>
        <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
          <span>P.IVA <strong>{e.piva}</strong></span>
          <CodiceConto e={e} puoModificare={puoModificare} onFatto={carica} />
        </div>
        <div className="ui-kpi-row" style={{ marginBottom: 12 }}>
          <KpiTile label="Saldo a oggi" value={formatEuro(e.saldo)} sub={e.saldo < -0.01 ? 'pagato in anticipo' : e.saldo > 0.01 ? 'da pagare' : 'in pari'}
            colore={e.saldo > 0.01 ? colors.danger : undefined} />
          {check && <KpiTile label="Da mettere a posto" value={formatEuro(e.check.da_sistemare)}
            sub={`${formatN(e.check.n_da_sistemare)} righe non barrate · ${formatN(e.check.n_barrate)} barrate`}
            colore={e.check.n_da_sistemare ? colors.danger : undefined} />}
          {e.passcom && <KpiTile label="Aperto in Passcom" value={formatEuro(e.passcom.aperto)}
            sub={`${formatN(e.passcom.n_scadenze)} righe nello scadenzario del ${formatData(e.data_fotografia)}`} />}
        </div>
        <div style={{ display: 'flex', gap: 32, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <Field label="Anni">
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
              {e.anni_disponibili.map(a => (
                <Checkbox key={a} label={String(a)} checked={(anni || []).includes(a)} onChange={on => cambiaAnno(a, on)} />
              ))}
            </div>
          </Field>
          <Field label="Verifica">
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
              <Checkbox label="Check" checked={check} onChange={cambiaCheck} />
              {check && <Checkbox label="Nascondi le barrate" checked={nascondiBarrate} onChange={setNascondiBarrate} />}
            </div>
          </Field>
        </div>
        {check && (
          <p className="ui-text-muted" style={{ marginBottom: 0 }}>
            Barrate le fatture e i pagamenti che si pareggiano (collegamenti certi, numero della fattura nella causale,
            stesso importo, somme di più righe); restano le righe da mettere a posto per arrivare a zero. La spunta si
            cambia a mano e resta salvata («auto» la riporta al pareggio automatico). Le righe prima dell'apertura non contano.
          </p>
        )}
      </Card>
      {e.note_generali.map(n => <Messaggio key={n} tipo="warn">{n}</Messaggio>)}

      {e.possibili.length > 0 && (
        <Card title="Pagamenti forse di questo fornitore" style={{ marginBottom: 0 }}>
          <p className="ui-text-muted" style={{ marginTop: 0 }}>
            In banca con un nome simile ma non abbastanza per collegarli da soli. Confermando il nome, HotelOS lo impara e
            collega tutti i pagamenti con quel nome (anche i prossimi). «Non sono suoi» li toglie dalla proposta (e
            può dire cosa sono, es. una restituzione di caparra).
          </p>
          <Table compact>
            <thead><tr><Th>Nome in banca</Th><Th num>Pagamenti</Th><Th num>Totale</Th><Th>Periodo</Th><Th></Th></tr></thead>
            <tbody>
              {e.possibili.map(g => (
                <tr key={g.nome_banca}>
                  <Td>{g.controparte}</Td><Td num>{formatN(g.n)}</Td><Td num>{formatEuro(g.importo)}</Td>
                  <Td muted>{formatData(g.dal)} – {formatData(g.al)}</Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>{puoModificare && <>
                    <Button size="sm" onClick={() => imparaNome(g)}>Sono suoi</Button>
                    <Button size="sm" variant="danger-soft" style={{ marginLeft: 4 }} onClick={() => setNonSuoi(g)}
                      title="Non sono di questo fornitore: di nessun fornitore, con la categoria se vuoi (es. restituzione caparra)">Non sono suoi</Button>
                  </>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
      {e.da_assegnare.length > 0 && (
        <Card title="Pagamenti con un nome simile anche ad altri fornitori">
          <Table compact>
            <thead><tr><Th>Data</Th><Th num>Importo</Th><Th>In banca</Th><Th>Altri possibili</Th><Th></Th></tr></thead>
            <tbody>
              {e.da_assegnare.map(m => (
                <tr key={m.movimento_id}>
                  <Td>{formatData(m.data)}</Td><Td num>{formatEuro(m.importo)}</Td><Td title={m.descrizione}>{m.controparte}</Td>
                  <Td muted>{m.fornitori.filter(f => f.piva !== piva).map(f => f.nome).join(', ')}</Td>
                  <Td>{puoModificare && <Button size="sm" onClick={() => assegnaQui(m)}>È suo</Button>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      {e.anni.map(b => (
        <Fragment key={b.anno}>
          <Card title={b.prima_apertura ? `${b.anno} — prima dell'apertura, solo da consultare`
            : `${b.anno} — saldo finale ${formatEuro(b.saldo_finale)}`}
          actions={b.chiusura_possibile && (puoModificare || b.chiusura_precedente) && (
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}
              title="L'anno riparte da zero: il saldo al 31/12 dell'anno prima è chiuso con una riga apposta (es. vecchie fatture pagate senza traccia nei dati)">
              <input type="checkbox" checked={b.chiusura_precedente} disabled={!puoModificare}
                onChange={ev => chiusura(b.anno, ev.target.checked)} />
              Considera chiuso l'anno precedente
            </label>
          )}>
            {b.righe.length === 0 && <p className="ui-text-muted" style={{ marginTop: 0 }}>Nessun movimento nell'anno.</p>}
            <TabellaAnno b={b} puoModificare={puoModificare} onNota={setNota} onTogli={togli} onAutomatico={automatico} onScontrino={scontrino} onVedi={setVedi}
              onContanti={r => setContanti({ cassaId: Number(r.chiave.slice(2)), data: r.data, importo: r.dare })}
              check={check} nascondiBarrate={nascondiBarrate} onCheck={salvaCheck} />
          </Card>
        </Fragment>
      ))}
      <p className="ui-text-muted">
        Gli estratti partono dal {formatData(e.apertura)}: il saldo di apertura è quanto ancora aperto in Passcom più le
        fatture precedenti pagate dopo; gli anni prima restano da consultare (in grigio) ma non contano.
        Ricostruito da fatture elettroniche e pagamenti (banca, contanti in Cassa, pagate a mano, carta), più i rimborsi
        ricevuti dal fornitore. Le fatture da pagare in contanti già chiuse in Passcom, senza uscita in Cassa, risultano
        pagate in contanti (presunto). In modalità Check, «Scontrino» su una spesa con carta o un'uscita di contante senza fattura (farmacia,
        supermercato, piccoli negozi) aggiunge il documento in Avere che la pareggia. In giallo le righe con cose da verificare. «Non è suo» toglie un pagamento attribuito
        a torto; «Nota» aggiunge un appunto alla riga.
      </p>

      {vedi && <VistaFattura id={vedi} onChiudi={() => setVedi(null)} />}
      {nonSuoi && <ModaleNonSuoi gruppo={nonSuoi} piva={piva} fornitore={e.nome} onChiudi={() => setNonSuoi(null)}
        onFatto={() => { setNonSuoi(null); carica() }} />}
      {nota && <ModaleNota riga={nota} piva={piva} onChiudi={() => setNota(null)} onFatto={() => { setNota(null); carica() }} />}
      {contanti && (
        <ModaleContanti cassaId={contanti.cassaId} data={contanti.data} importo={contanti.importo} collegata={!!contanti.cassaId}
          piva={piva} fornitore={e.nome} fornitoreFisso={!contanti.cassaId}
          onChiudi={() => setContanti(null)} onFatto={() => { setContanti(null); carica() }} />
      )}
    </div>
  )
}

// ── Scheda ─────────────────────────────────────────────────────────────────────

export default function TabFornitori({ permessi, pivaIniziale }) {
  const [dati, setDati] = useState(null)
  const [errore, setErrore] = useState(null)
  const [piva, setPiva] = useState(pivaIniziale || null)
  const [vista, setVista] = useState(VISTA_INIZIALE)
  const scroll = useRef(0)            // posizione nella pagina dell'elenco, ripresa tornando con ←

  const carica = useCallback(() => {
    api.get('/tesoreria/fornitori').then(r => setDati(r.data)).catch(e => setErrore(mostraErrore(e)))
  }, [])
  useEffect(() => { carica() }, [carica])

  const apri = p => { scroll.current = window.scrollY; setPiva(p); window.scrollTo(0, 0) }
  const torna = (azzera) => {
    if (azzera) setVista(VISTA_INIZIALE)
    const y = azzera ? 0 : scroll.current
    setPiva(null)
    carica()
    requestAnimationFrame(() => window.scrollTo(0, y))
  }
  if (piva) return <Estratto piva={piva} permessi={permessi} onIndietro={() => torna(false)} onTutti={() => torna(true)} />
  if (errore) return <Messaggio>{errore}</Messaggio>
  if (!dati) return <Loading />
  return <Elenco dati={dati} onApri={apri} permessi={permessi} onCambio={carica} vista={vista} setVista={setVista} />
}
