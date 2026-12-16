// PDF delle fatture originali dei fornitori esteri (Google, Meta, Canva, OpenAI…) allegati alle autofatture TD16–19
// dello studio (v4.57.0). Si caricano PDF singoli o lo ZIP di una cartella scaricata da Drive: il backend abbina da
// solo per data e numero citati nell'autofattura; quelli rimasti si abbinano a mano qui sotto. Usato in "Import e saldi".
// Sotto: storico dei PDF caricati e autofatture ancora senza PDF, per sapere quali file prendere dalla cartella (v4.61.0).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { colors } from '../../styles/tokens.js'
import api from '../../api/client.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import {
  Badge, Button, Card, DropZone, Field, KpiTile, Loading, Messaggio, SectionTitle, Select, StatoVuoto, Table, Td, Th, useAvvisi,
} from '../../components/ui'
import { useRidotto } from './helpers.jsx'
import VistaFattura from './VistaFattura.jsx'

const TIMEOUT = 300000         // una cartella di un anno: qualche centinaio di MB da caricare

const collegate = f => f.collegate.map(c => `${c.numero || '?'}${c.data ? ` del ${formatData(c.data)}` : ''}`).join(', ')

const etichetta = f => `${formatData(f.data)} · ${f.fornitore} · n. ${f.numero} · ${formatEuro(f.imponibile)}` +
  (f.collegate.length ? ` (fatt. ${f.collegate.map(c => `${c.numero || '?'}${c.data ? ` del ${formatData(c.data)}` : ''}`).join(', ')})` : '')

function RigaDaAbbinare({ p, token, autofatture, onAbbinato }) {
  const [scelta, setScelta] = useState(p.candidate.length === 1 ? String(p.candidate[0]) : '')
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()
  const candidate = autofatture.filter(f => p.candidate.includes(f.fattura_id))
  const altre = autofatture.filter(f => !p.candidate.includes(f.fattura_id) && !f.ha_pdf)

  async function abbina() {
    setLavoro(true)
    try {
      await api.post('/tesoreria/fatture/pdf-esteri/assegna', { token, chiave: p.chiave, fattura_id: Number(scelta) })
      avvisi.successo(`«${p.nome}» allegato all'autofattura`)
      onAbbinato(p.chiave)
    } catch (e) {
      avvisi.errore(mostraErrore(e))
      setLavoro(false)
    }
  }

  return (
    <tr>
      <Td style={{ whiteSpace: 'normal', minWidth: 200 }}>
        {p.nome}
        <div className="ui-text-muted">
          {p.illeggibile ? 'PDF non leggibile' : p.nota || (p.date.length ? `date nel PDF: ${p.date.slice(0, 4).map(formatData).join(', ')}` : 'nessuna data nel PDF')}
        </div>
      </Td>
      <Td style={{ minWidth: 380 }}>
        <Select value={scelta} onChange={e => setScelta(e.target.value)} style={{ width: '100%' }}>
          <option value="">— non è una fattura estera / scegli l'autofattura —</option>
          {candidate.length > 0 && (
            <optgroup label="Compatibili">
              {candidate.map(f => <option key={f.fattura_id} value={f.fattura_id}>{etichetta(f)}</option>)}
            </optgroup>
          )}
          <optgroup label="Autofatture estere senza PDF">
            {altre.map(f => <option key={f.fattura_id} value={f.fattura_id}>{etichetta(f)}</option>)}
          </optgroup>
        </Select>
      </Td>
      <Td><Button size="sm" onClick={abbina} disabled={!scelta || lavoro}>Abbina</Button></Td>
    </tr>
  )
}

function Esito({ r, onCambio }) {
  const [autofatture, setAutofatture] = useState(null)
  const [restanti, setRestanti] = useState(r.da_abbinare)
  useEffect(() => {
    if (!r.da_abbinare.length) return
    api.get('/tesoreria/fatture/pdf-esteri/autofatture').then(x => setAutofatture(x.data))
      .catch(() => setAutofatture([]))     // lista di supporto: senza, si abbina dalla scheda della fattura
  }, [r])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 12 }}>
      <div className="ui-kpi-row">
        <KpiTile label="Abbinati" value={formatN(r.abbinati.length)} />
        <KpiTile label="Già caricati" value={formatN(r.gia_presenti.length)} sub="saltati" />
        <KpiTile label="Da abbinare" value={formatN(restanti.length)} colore={restanti.length ? colors.warning : undefined} />
        <KpiTile label="Ignorati" value={formatN(r.ignorati.length)} sub="non sono PDF" />
      </div>
      {r.abbinati.length > 0 && (
        <Table compact maxHeight="30vh">
          <thead><tr><Th>PDF</Th><Th>Fornitore</Th><Th>Autofattura</Th><Th>Fattura estera</Th><Th num>Imponibile</Th></tr></thead>
          <tbody>
            {r.abbinati.map(a => (
              <tr key={a.nome + a.fattura_id}>
                <Td>{a.nome}</Td><Td>{a.fornitore}</Td><Td>n. {a.numero} del {formatData(a.data)}</Td>
                <Td muted>{collegate(a)}</Td>
                <Td num>{formatEuro(a.imponibile)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {restanti.length > 0 && (
        <>
          <p className="ui-text-muted" style={{ margin: 0 }}>
            PDF non abbinati in automatico (data o numero non trovati, più autofatture compatibili, oppure documenti che
            non sono fatture estere: questi si lasciano così). Restano disponibili per 24 ore.
          </p>
          {!autofatture ? <Loading /> : (
            <Table compact maxHeight="40vh">
              <thead><tr><Th>PDF</Th><Th>Autofattura</Th><Th></Th></tr></thead>
              <tbody>
                {restanti.map(p => (
                  <RigaDaAbbinare key={p.chiave} p={p} token={r.token} autofatture={autofatture}
                    onAbbinato={k => { setRestanti(x => x.filter(y => y.chiave !== k)); onCambio() }} />
                ))}
              </tbody>
            </Table>
          )}
        </>
      )}
    </div>
  )
}

function StoricoPdf({ storico, onVedi }) {
  const ridotto = useRidotto(storico)
  if (!storico) return <Loading />
  if (!storico.length) return <StatoVuoto>Nessun PDF caricato.</StatoVuoto>
  return (
    <>
      <Table compact>
        <thead><tr><Th>Caricato</Th><Th>PDF</Th><Th>Fornitore</Th><Th>Autofattura</Th><Th>Fattura estera</Th><Th num>Imponibile</Th><Th>Abbinamento</Th><Th></Th></tr></thead>
        <tbody>
          {ridotto.visibili.map(p => (
            <tr key={p.id}>
              <Td muted style={{ whiteSpace: 'nowrap' }}>{formatData(p.created_at?.slice(0, 10))} {p.utente || ''}</Td>
              <Td style={{ whiteSpace: 'normal', minWidth: 160 }}>{p.nome}</Td>
              <Td>{p.fornitore}</Td>
              <Td style={{ whiteSpace: 'nowrap' }}>n. {p.numero} del {formatData(p.data)}</Td>
              <Td muted>{collegate(p) || '—'}</Td>
              <Td num>{formatEuro(p.imponibile)}</Td>
              <Td>{p.abbinamento === 'manuale' ? <Badge tono="info">a mano</Badge> : <Badge tono="ok">automatico</Badge>}</Td>
              <Td><Button size="sm" variant="ghost" onClick={() => onVedi(p.fattura_id)}>Vedi</Button></Td>
            </tr>
          ))}
        </tbody>
      </Table>
      {ridotto.piede}
    </>
  )
}

function SenzaPdf({ autofatture, onVedi }) {
  const [fornitore, setFornitore] = useState('')
  const senza = useMemo(() => (autofatture || []).filter(f => !f.ha_pdf), [autofatture])
  const fornitori = useMemo(() => {
    const n = {}
    senza.forEach(f => { n[f.fornitore] = (n[f.fornitore] || 0) + 1 })
    return Object.entries(n).sort((a, b) => a[0].localeCompare(b[0], 'it'))
  }, [senza])
  const filtrate = useMemo(() => fornitore ? senza.filter(f => f.fornitore === fornitore) : senza, [senza, fornitore])
  const ridotto = useRidotto(filtrate, 10)
  if (!autofatture) return <Loading />
  if (!senza.length) return <StatoVuoto>Tutte le autofatture estere hanno il loro PDF.</StatoVuoto>
  return (
    <>
      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', marginBottom: 8, flexWrap: 'wrap' }}>
        <Field label="Fornitore">
          <Select value={fornitore} onChange={e => setFornitore(e.target.value)}>
            <option value="">Tutti ({formatN(senza.length)})</option>
            {fornitori.map(([nome, n]) => <option key={nome} value={nome}>{nome} ({formatN(n)})</option>)}
          </Select>
        </Field>
      </div>
      <Table compact>
        <thead><tr><Th>Fornitore</Th><Th>Autofattura</Th><Th>Fattura estera da cercare</Th><Th num>Imponibile</Th><Th></Th></tr></thead>
        <tbody>
          {ridotto.visibili.map(f => (
            <tr key={f.fattura_id}>
              <Td>{f.fornitore}</Td>
              <Td style={{ whiteSpace: 'nowrap' }}>n. {f.numero} del {formatData(f.data)}</Td>
              <Td>{collegate(f) || <span className="ui-text-muted">non indicata dallo studio</span>}</Td>
              <Td num>{formatEuro(f.imponibile)}</Td>
              <Td><Button size="sm" variant="ghost" onClick={() => onVedi(f.fattura_id)}>Vedi</Button></Td>
            </tr>
          ))}
        </tbody>
      </Table>
      {ridotto.piede}
    </>
  )
}

export default function ImportPdfEsteri({ permessi, onCambio }) {
  const [esito, setEsito] = useState(null)
  const [errore, setErrore] = useState(null)
  const [lavoro, setLavoro] = useState(false)
  const [storico, setStorico] = useState(null)
  const [autofatture, setAutofatture] = useState(null)
  const [vedi, setVedi] = useState(null)
  const coda = useRef([])
  const avvisi = useAvvisi()

  const caricaElenchi = useCallback(async () => {
    try {
      const [s, a] = await Promise.all([
        api.get('/tesoreria/fatture/pdf-esteri/storico'), api.get('/tesoreria/fatture/pdf-esteri/autofatture')])
      setStorico(s.data); setAutofatture(a.data)
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { caricaElenchi() }, [caricaElenchi])

  function cambiato() { caricaElenchi(); onCambio() }

  async function invia() {
    const files = coda.current
    coda.current = []
    if (!files.length) return
    setLavoro(true); setErrore(null); setEsito(null)
    const fd = new FormData()
    files.forEach(f => fd.append('files', f))
    try {
      const r = await api.post('/tesoreria/fatture/pdf-esteri', fd, { timeout: TIMEOUT })
      setEsito({ ...r.data, n: Date.now() })
      cambiato()
    } catch (e) {
      setErrore(mostraErrore(e, 'Caricamento dei PDF non riuscito'))
    } finally {
      setLavoro(false)
    }
  }

  // DropZone chiama onFile una volta per file: si raccolgono e si mandano insieme
  function aggiungi(f) {
    coda.current.push(f)
    if (coda.current.length === 1) setTimeout(invia, 0)
  }

  return (
    <Card title="PDF delle fatture estere (Google, Meta…)">
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        Per gli acquisti dall'estero lo SDI riceve solo l'autofattura dello studio (TD16–TD19). Il PDF originale
        del fornitore si carica qui: viene allegato all'autofattura che ne cita numero e data, e si vede in «Vedi fattura»
        come il PDF delle fatture italiane. Si può caricare la cartella intera (in Drive: tasto destro → Scarica → ZIP):
        i PDF già caricati e i documenti che non sono fatture estere vengono saltati.
      </p>
      {permessi.puo_importare && (
        <DropZone accept=".pdf,.zip" icona="🌍" multiple onFile={aggiungi} disabled={lavoro}
          titolo="Trascina qui i PDF o lo ZIP della cartella, oppure clicca per sceglierli"
          sottotitolo="Uno o più PDF, uno o più ZIP." />
      )}
      {lavoro && <Loading testo="Caricamento e lettura dei PDF…" />}
      <Messaggio>{errore}</Messaggio>
      {esito && <Esito key={esito.n} r={esito} onCambio={cambiato} />}
      <SectionTitle as="h3" style={{ marginTop: 20 }}>Ultimi PDF caricati</SectionTitle>
      <StoricoPdf storico={storico} onVedi={setVedi} />
      <SectionTitle as="h3" style={{ marginTop: 20 }}>Autofatture estere ancora senza PDF</SectionTitle>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        Sono le fatture da cercare nella cartella del commercialista: numero e data della fattura estera sono quelli
        scritti dallo studio nell'autofattura (spesso solo le ultime cifre del numero).
      </p>
      <SenzaPdf autofatture={autofatture} onVedi={setVedi} />
      {vedi && <VistaFattura id={vedi} onChiudi={() => setVedi(null)} />}
    </Card>
  )
}
