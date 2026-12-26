// PDF delle fatture originali dei fornitori esteri (Google, Meta, Canva, OpenAI…) allegati alle autofatture TD16–19
// dello studio (v4.57.0). Sola lettura dalla v4.70.0: si caricano e si abbinano in HotelOS v5. Qui lo storico dei PDF
// caricati e le autofatture ancora senza PDF, per sapere quali file prendere dalla cartella (v4.61.0).
import { useCallback, useEffect, useMemo, useState } from 'react'
import api from '../../api/client.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import {
  Badge, Button, Card, Field, Loading, SectionTitle, Select, StatoVuoto, Table, Td, Th, useAvvisi,
} from '../../components/ui'
import { AvvisoV5, useRidotto } from './helpers.jsx'
import VistaFattura from './VistaFattura.jsx'

const collegate = f => f.collegate.map(c => `${c.numero || '?'}${c.data ? ` del ${formatData(c.data)}` : ''}`).join(', ')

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

export default function ImportPdfEsteri() {
  const [storico, setStorico] = useState(null)
  const [autofatture, setAutofatture] = useState(null)
  const [vedi, setVedi] = useState(null)
  const avvisi = useAvvisi()

  const caricaElenchi = useCallback(async () => {
    try {
      const [s, a] = await Promise.all([
        api.get('/tesoreria/fatture/pdf-esteri/storico'), api.get('/tesoreria/fatture/pdf-esteri/autofatture')])
      setStorico(s.data); setAutofatture(a.data)
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { caricaElenchi() }, [caricaElenchi])

  return (
    <Card title="PDF delle fatture estere (Google, Meta…)">
      <AvvisoV5 cosa="i PDF si caricano, si abbinano e si tolgono" pagina="pdf-esteri" etichetta="PDF delle fatture estere" />
      <p className="ui-text-muted">
        Per gli acquisti dall'estero lo SDI riceve solo l'autofattura dello studio (TD16–TD19): il PDF originale del
        fornitore viene allegato all'autofattura che ne cita numero e data, e si vede in «Vedi fattura».
      </p>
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
