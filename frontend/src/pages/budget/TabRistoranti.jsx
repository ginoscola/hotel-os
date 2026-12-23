import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { ExportMenu } from '../../components/ExportMenu.jsx'
import {
  HotelTag, KpiTile, Loading, Messaggio, SectionTitle, Table, Td, Th,
} from '../../components/ui'
import { formatEuro, mostraErrore } from '../../utils/format.js'
import { coloreSegno, conSegno } from './helpers.js'

const MESI = ['', 'Gennaio', 'Febbraio', 'Marzo', 'Aprile', 'Maggio', 'Giugno',
  'Luglio', 'Agosto', 'Settembre', 'Ottobre', 'Novembre', 'Dicembre']

const fmtGiorno = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`
const conSegnoEuro = (v) => conSegno(v, formatEuro)
const zeroComeVuoto = (v) => v ? formatEuro(v) : '—'

function CellaBudget({ valore, note }) {
  return <span title={note || undefined}>{zeroComeVuoto(valore)}</span>
}

export default function TabRistoranti({ anno, version }) {
  const [dati, setDati] = useState(null)
  const [errore, setErrore] = useState(null)

  const carica = useCallback(async () => {
    try {
      const { data } = await api.get(`/budget-ristoranti/${anno}?version=${version}`)
      setDati(data)
      setErrore(null)
    } catch (e) {
      setErrore(mostraErrore(e, 'Errore caricamento budget ristoranti'))
    }
  }, [anno, version])

  useEffect(() => { setDati(null); carica() }, [carica])

  if (errore) return <Messaggio tipo="err" onChiudi={() => setErrore(null)}>{errore}</Messaggio>
  if (!dati) return <Loading />

  const { ristoranti, settimane, mesi, totali } = dati
  const tot = totali.totale

  return (
    <div>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        Importi IVA inclusa. Mare Mosso: solo clienti esterni, gli ospiti Du Parc sono nel F&amp;B del budget Du Parc.
        Il consuntivo viene dai corrispettivi inseriti a mano.
      </p>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' }}>
        <Messaggio tipo="info">
          Dal 23/12/2026 il budget dei ristoranti si scrive in <strong>HotelOS v5</strong> (anche il riempimento
          dall'anno precedente); qui resta la consultazione.{' '}
          <a href={`https://hotelos5.kmdimare-hub.com/m/budget/ristoranti?anno=${anno}${version !== 'v1' ? `&versione=${version}` : ''}`}
            target="_blank" rel="noopener noreferrer">Apri il budget ristoranti in HotelOS v5</a>
        </Messaggio>
        <div style={{ marginLeft: 'auto' }}>
          <ExportMenu
            url={`/budget-ristoranti/${anno}/export?version=${version}`}
            nome={`Budget_ristoranti_${anno}_${version}`}
          />
        </div>
      </div>

      <div className="ui-kpi-row">
        <KpiTile label="Budget" value={formatEuro(tot.budget)} minWidth={170} />
        <KpiTile label="Consuntivo" value={formatEuro(tot.consuntivo)} minWidth={170} />
        <KpiTile
          label="Scostamento"
          value={conSegnoEuro(tot.scostamento)}
          colore={coloreSegno(tot.scostamento)}
          sub={`sulle settimane chiuse${tot.scostamento_pct != null ? ` (${(tot.scostamento_pct * 100).toFixed(1)}%)` : ''}`}
          minWidth={170}
        />
        <KpiTile label="Proiezione" value={formatEuro(tot.proiezione)} sub="consuntivo + budget restante" minWidth={170} />
      </div>

      <Table compact style={{ marginBottom: 24 }}>
        <thead>
          <tr>
            <Th rowSpan={2}>Settimana</Th>
            <Th rowSpan={2}>Mese</Th>
            {ristoranti.map(r => <Th key={r.code} colSpan={3} center gruppo>{r.nome}</Th>)}
            <Th colSpan={2} center gruppo>Totale</Th>
          </tr>
          <tr className="sub">
            {ristoranti.map(r => [
              <Th key={`${r.code}-b`} num gruppo>Budget</Th>,
              <Th key={`${r.code}-c`} num>Consuntivo</Th>,
              <Th key={`${r.code}-s`} num>Δ</Th>,
            ])}
            <Th num gruppo>Budget</Th>
            <Th num>Consuntivo</Th>
          </tr>
        </thead>
        <tbody>
          {settimane.map(s => {
            const budget = ristoranti.reduce((t, r) => t + (s[r.code].budget || 0), 0)
            const consuntivo = ristoranti.reduce((t, r) => t + (s[r.code].consuntivo || 0), 0)
            return (
              <tr key={s.week_start}>
                <Td>{fmtGiorno(s.week_start)}–{fmtGiorno(s.week_end)}</Td>
                <Td muted>{MESI[s.mese]}</Td>
                {ristoranti.map(r => {
                  const c = s[r.code]
                  return [
                    <Td key={`${r.code}-b`} num gruppo>
                      <CellaBudget valore={c.budget} note={c.note} />
                    </Td>,
                    <Td key={`${r.code}-c`} num>{c.consuntivo != null ? formatEuro(c.consuntivo) : '—'}</Td>,
                    <Td key={`${r.code}-s`} num style={{ color: coloreSegno(c.scostamento) }}>{conSegnoEuro(c.scostamento)}</Td>,
                  ]
                })}
                <Td num gruppo>{zeroComeVuoto(budget)}</Td>
                <Td num>{zeroComeVuoto(consuntivo)}</Td>
              </tr>
            )
          })}
          <tr className="ui-riga-totale">
            <Td colSpan={2}>TOTALE</Td>
            {ristoranti.map(r => [
              <Td key={`${r.code}-b`} num gruppo>{formatEuro(totali[r.code].budget)}</Td>,
              <Td key={`${r.code}-c`} num>{formatEuro(totali[r.code].consuntivo)}</Td>,
              <Td key={`${r.code}-s`} num>{conSegnoEuro(totali[r.code].scostamento)}</Td>,
            ])}
            <Td num gruppo>{formatEuro(tot.budget)}</Td>
            <Td num>{formatEuro(tot.consuntivo)}</Td>
          </tr>
        </tbody>
      </Table>

      <SectionTitle>Per mese contabile</SectionTitle>
      <Table compact>
        <thead>
          <tr>
            <Th>Mese</Th>
            {ristoranti.map(r => [
              <Th key={`${r.code}-b`} num gruppo><HotelTag code={r.code} /> Budget</Th>,
              <Th key={`${r.code}-c`} num>Consuntivo</Th>,
            ])}
            <Th num gruppo>Totale budget</Th>
            <Th num>Totale consuntivo</Th>
            <Th num>Proiezione</Th>
          </tr>
        </thead>
        <tbody>
          {mesi.filter(m => m.totale.budget || m.totale.consuntivo).map(m => (
            <tr key={`${m.anno}-${m.mese}`}>
              <Td>{MESI[m.mese]}</Td>
              {ristoranti.map(r => [
                <Td key={`${r.code}-b`} num gruppo>{zeroComeVuoto(m[r.code].budget)}</Td>,
                <Td key={`${r.code}-c`} num>{zeroComeVuoto(m[r.code].consuntivo)}</Td>,
              ])}
              <Td num gruppo>{zeroComeVuoto(m.totale.budget)}</Td>
              <Td num>{zeroComeVuoto(m.totale.consuntivo)}</Td>
              <Td num>{zeroComeVuoto(m.totale.proiezione)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  )
}
