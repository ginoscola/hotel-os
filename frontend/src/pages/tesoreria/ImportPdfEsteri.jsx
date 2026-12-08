// PDF delle fatture originali dei fornitori esteri (Google, Meta, Canva, OpenAI…) allegati alle autofatture TD17–19
// dello studio (v4.57.0). Si caricano PDF singoli o lo ZIP di una cartella scaricata da Drive: il backend abbina da
// solo per data e numero citati nell'autofattura; quelli rimasti si abbinano a mano qui sotto. Usato in "Import e saldi".
import { useEffect, useRef, useState } from 'react'
import { colors } from '../../styles/tokens.js'
import api from '../../api/client.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import {
  Button, Card, DropZone, KpiTile, Loading, Messaggio, Select, Table, Td, Th, useAvvisi,
} from '../../components/ui'

const TIMEOUT = 300000         // una cartella di un anno: qualche centinaio di MB da caricare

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
                <Td muted>{a.collegate.map(c => `${c.numero || '?'}${c.data ? ` del ${formatData(c.data)}` : ''}`).join(', ')}</Td>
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

export default function ImportPdfEsteri({ permessi, onCambio }) {
  const [esito, setEsito] = useState(null)
  const [errore, setErrore] = useState(null)
  const [lavoro, setLavoro] = useState(false)
  const coda = useRef([])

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
      onCambio()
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
        Per gli acquisti dall'estero lo SDI riceve solo l'autofattura dello studio (TD17, TD18, TD19). Il PDF originale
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
      {esito && <Esito key={esito.n} r={esito} onCambio={onCambio} />}
    </Card>
  )
}
