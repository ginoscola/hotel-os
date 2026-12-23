import { useState, useEffect, useCallback, useMemo } from 'react'
import {
  LineChart, Line, BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts'
import api from '../api/client.js'
import { formatData, formatEuro, formatPerc, formatN, mostraErrore, erroreDaSegnalare } from '../utils/format.js'
import pastReferenceArea from '../components/PastReferenceArea.jsx'
import { ExportMenu } from '../components/ExportMenu.jsx'
import SpiegazionePrevisione from '../components/SpiegazionePrevisione.jsx'
import TabRistoranti from './budget/TabRistoranti.jsx'
import { ConfrontoRistorante, ProiezioneRistorante } from './budget/VisteRistorante.jsx'
import { COLORE_ACTUAL, COLORE_BUDGET, NOTA_MESI, TREND, calcolaMeseContabile, coloreSegno, conSegno, labelSettimana, perMeseContabile } from './budget/helpers.js'
import {
  Badge, Card, Field, HotelTag, KpiTile, Loading, Messaggio,
  PageHeader, SectionTitle, SegmentedControl, Select, StatoVuoto, Table, Tabs, Td, Th, useAvvisi,
} from '../components/ui'
import { colors } from '../styles/tokens.js'

const MESI_IT = [
  'Gennaio', 'Febbraio', 'Marzo', 'Aprile', 'Maggio', 'Giugno',
  'Luglio', 'Agosto', 'Settembre', 'Ottobre', 'Novembre', 'Dicembre',
]
const HOTEL_CODES = ['CLB', 'DPH', 'INT']
const HOTEL_NOMI = { CLB: 'Club Hotel', DPH: 'Hotel Du Parc', INT: 'Hotel International' }
const RISTORANTI_NOMI = { MMS: 'Mare Mosso', BON: 'Buona Onda' }

// Calcolo KPI budget lato frontend (speculare a budget_calculator.py).
// occupancy: % 0-100 (input); adrFnb/adrExtra: € per camera venduta (input).
// camere_vendute e tutti i KPI sono derivati.
function calcolaKpiFrontend(occupancy, adr, adrFnb, adrExtra, roomsAvail) {
  if (!occupancy || !adr) return {}
  const ra = roomsAvail || 0
  const camere = ra ? Math.round(occupancy / 100 * ra) : null
  if (camere === null) return {}
  const revRooms = camere * adr
  const revFnb   = camere * (adrFnb   || 0)
  const revExtra = camere * (adrExtra  || 0)
  const revTotal = revRooms + revFnb + revExtra
  const sd = (n, d) => d ? n / d : null
  return {
    rooms_sold: camere,
    revenue_rooms: revRooms,
    revenue_fnb: revFnb,
    revenue_extra: revExtra,
    revenue_total: revTotal,
    occupancy,
    revpar:    sd(revRooms, ra),
    trevpar:   sd(revTotal, ra),
    rmc:       sd(revTotal, camere),
    inc_rooms: sd(revRooms * 100, revTotal),
    inc_fnb:   sd(revFnb   * 100, revTotal),
    inc_extra: sd(revExtra * 100, revTotal),
  }
}

// Camere disponibili per una settimana dalla stagione già caricata.
function roomsAvailabileSettimana(ws, stagione) {
  if (!stagione) return null
  const open  = new Date(stagione.open_date  + 'T00:00:00')
  const close = new Date(stagione.close_date + 'T00:00:00')
  let giorni = 0
  for (let i = 0; i < 7; i++) {
    const d = new Date(ws + 'T00:00:00')
    d.setDate(d.getDate() + i)
    if (d >= open && d <= close) giorni++
  }
  return giorni > 0 ? stagione.total_rooms * giorni : null
}

const numInput = (v) => parseFloat(String(v || '').replace(',', '.')) || null

// Valori di una riga della tab Inserimento: input (edit locale > DB) + KPI ricalcolati
function valoriRiga(s, edit, stagione) {
  const occupancy = numInput(edit.occupancy ?? s.occupancy)
  const adr       = numInput(edit.adr ?? s.adr)
  const adrFnb    = numInput(edit.adr_fnb ?? s.adr_fnb)
  const adrExtra  = numInput(edit.adr_extra ?? s.adr_extra)
  // Per righe senza DB: cam.disp. dal frontend
  const ra = s.rooms_available_budget ?? s.rooms_available
    ?? roomsAvailabileSettimana(s.week_start, stagione)
  const kpi = calcolaKpiFrontend(occupancy, adr, adrFnb, adrExtra, ra)
  return { occupancy, adr, adrFnb, adrExtra, ra, kpi }
}

// Somme delle settimane e KPI sui totali (mai media delle settimane)
function aggregaInserimento(settimane, localEdit, stagione) {
  const t = { ra: 0, rs: 0, rooms: 0, fnb: 0, extra: 0, tot: 0 }
  for (const s of settimane) {
    const { ra, kpi } = valoriRiga(s, localEdit[s.week_start] || {}, stagione)
    t.ra += ra || 0
    if (kpi.rooms_sold == null) continue
    t.rs += kpi.rooms_sold
    t.rooms += kpi.revenue_rooms
    t.fnb += kpi.revenue_fnb
    t.extra += kpi.revenue_extra
    t.tot += kpi.revenue_total
  }
  const sd = (n, d) => d ? n / d : null
  return {
    ...t,
    occupancy: sd(t.rs * 100, t.ra),
    adr: sd(t.rooms, t.rs),
    adrFnb: sd(t.fnb, t.rs),
    adrExtra: sd(t.extra, t.rs),
    incFnb: sd(t.fnb * 100, t.tot),
    revpar: sd(t.rooms, t.ra),
    trevpar: sd(t.tot, t.ra),
  }
}

// Riga di sola lettura della tabella mensile e della riga TOTALE
function CelleAggregato({ t }) {
  return <>
    <Td num>{t.ra ? formatN(t.ra) : '—'}</Td>
    <Td num>{t.occupancy != null ? formatPerc(t.occupancy) : '—'}</Td>
    <Td num>{t.adr != null ? formatEuro(t.adr) : '—'}</Td>
    <Td num>{t.adrFnb != null ? formatEuro(t.adrFnb) : '—'}</Td>
    <Td num>{t.adrExtra != null ? formatEuro(t.adrExtra) : '—'}</Td>
    <Td num>{t.rs ? formatN(t.rs) : '—'}</Td>
    <Td num>{t.incFnb != null ? formatPerc(t.incFnb) : '—'}</Td>
    <Td num>{t.revpar != null ? formatEuro(t.revpar) : '—'}</Td>
    <Td num>{t.trevpar != null ? formatEuro(t.trevpar) : '—'}</Td>
    <Td num>{t.tot ? formatEuro(t.tot) : '—'}</Td>
  </>
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 1 — Inserimento Budget (sola lettura: dal 23/12/2026 si modifica in HotelOS v5)
// ─────────────────────────────────────────────────────────────────────────────
const URL_BUDGET_V5 = 'https://hotelos5.kmdimare-hub.com/m/budget'

function TabInserimento({ hotel, anno, version, onVersionChange }) {
  const [settimane, setSettimane] = useState([])   // da GET /budget
  const [stagione, setStagione] = useState(null)    // da GET /hotels/{code}/seasons/{year}
  const [versioni, setVersioni] = useState(['v1'])
  const [loading, setLoading] = useState(false)
  const [errore, setErrore] = useState(null)

  const caricaDati = useCallback(async () => {
    setLoading(true)
    setErrore(null)
    try {
      const [respBudget, respStag, respVers] = await Promise.all([
        api.get(`/budget/${hotel}/${anno}?version=${version}`),
        // Stagione e versioni sono di supporto: senza, si mostrano solo le settimane compilate e la v1
        api.get(`/hotels/${hotel}/seasons/${anno}`).catch(() => ({ data: null })),
        api.get(`/budget/${hotel}/${anno}/versions`).catch(() => ({ data: { versions: ['v1'] } })),
      ])
      setSettimane(respBudget.data || [])
      setStagione(respStag.data)
      setVersioni(respVers.data.versions.length ? respVers.data.versions : ['v1'])
    } catch (e) {
      setErrore(mostraErrore(e))
    } finally {
      setLoading(false)
    }
  }, [hotel, anno, version])

  useEffect(() => { caricaDati() }, [caricaDati])

  // Genera tutte le settimane della stagione (incluse quelle senza budget)
  const tutteLeSettimane = useMemo(() => {
    if (!stagione) return settimane
    const open = stagione.open_date
    const close = stagione.close_date
    if (!open || !close) return settimane
    // Calcola primo sabato ≤ open_date
    const d = new Date(open + 'T00:00:00')
    while (d.getDay() !== 6) d.setDate(d.getDate() - 1)
    // Data locale, non toISOString(): in UTC+1/+2 la mezzanotte del sabato diventerebbe venerdì
    const iso = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`
    const weeks = []
    while (iso(d) <= close) {
      weeks.push(iso(d))
      d.setDate(d.getDate() + 7)
    }
    const budgetMap = Object.fromEntries(settimane.map(s => [s.week_start, s]))
    return weeks.map(ws => budgetMap[ws] || { week_start: ws, _vuota: true })
  }, [stagione, settimane])

  const totali = useMemo(() => aggregaInserimento(tutteLeSettimane, {}, stagione), [tutteLeSettimane, stagione])
  const perMese = useMemo(
    () => perMeseContabile(tutteLeSettimane, s => s.week_start)
      .map(m => ({ ...m, ...aggregaInserimento(m.settimane, {}, stagione) })),
    [tutteLeSettimane, stagione],
  )

  return (
    <div>
      <Messaggio tipo="info">
        Dal 23/12/2026 il budget si inserisce e si modifica in <strong>HotelOS v5</strong> (nuove versioni, import da
        Excel, riempimento dall'anno precedente). Qui resta la consultazione con gli stessi dati.{' '}
        <a href={`${URL_BUDGET_V5}/inserimento?hotel=${hotel}&anno=${anno}${version !== 'v1' ? `&versione=${version}` : ''}`}
          target="_blank" rel="noopener noreferrer">Apri l'inserimento in HotelOS v5</a>
      </Messaggio>
      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', margin: '16px 0', flexWrap: 'wrap' }}>
        <Field label="Versione">
          <Select value={version} onChange={e => onVersionChange(e.target.value)}>
            {versioni.map(v => <option key={v} value={v}>{v}</option>)}
          </Select>
        </Field>
        <div style={{ marginLeft: 'auto' }} title="Il file Excel si può modificare e reimportare in HotelOS v5">
          <ExportMenu url={`/budget/${hotel}/${anno}/export?version=${version}`} nome={`Budget_${hotel}_${anno}_${version}`} />
        </div>
      </div>

      <Messaggio tipo="err" onChiudi={() => setErrore(null)}>{errore}</Messaggio>
      {loading && <Loading />}

      {!loading && tutteLeSettimane.length > 0 && (
        <>
          <Table compact>
            <thead>
              <tr>
                <Th>Settimana</Th>
                <Th>Mese</Th>
                <Th num>Cam.Disp.</Th>
                <Th num>Occup%</Th>
                <Th num>ADR Cam.</Th>
                <Th num>ADR F&B</Th>
                <Th num>ADR Extra</Th>
                <Th num>Cam.Vend.</Th>
                <Th num>Inc.F&B%</Th>
                <Th num>RevPAR</Th>
                <Th num>TrevPAR</Th>
                <Th num>Rev.Totale</Th>
              </tr>
            </thead>
            <tbody>
              {tutteLeSettimane.map((s) => {
                const ws = s.week_start
                const vuota = !!s._vuota
                const { occupancy, adr, adrFnb, adrExtra, ra, kpi } = valoriRiga(s, {}, stagione)
                const { mese: mc, anno: ac } = s.mese_contabile
                  ? { mese: s.mese_contabile, anno: s.anno_contabile }
                  : calcolaMeseContabile(ws)
                const mese = `${MESI_IT[mc - 1].slice(0, 3)} ${ac}`
                // Settimana senza budget in DB → attenuata; con budget ma senza occupancy → da compilare
                const classeRiga = vuota ? 'ui-riga-attenuata' : (occupancy ? undefined : 'ui-riga-avviso')
                return (
                  <tr key={ws} className={classeRiga}>
                    <Td style={{ whiteSpace: 'nowrap' }} title={s.notes || undefined}>{labelSettimana(ws)}</Td>
                    <Td>{mese}</Td>
                    <Td num>{ra ? formatN(ra) : '—'}</Td>
                    <Td num>{occupancy != null ? formatPerc(occupancy) : '—'}</Td>
                    <Td num>{adr != null ? formatEuro(adr) : '—'}</Td>
                    <Td num>{adrFnb != null ? formatEuro(adrFnb) : '—'}</Td>
                    <Td num>{adrExtra != null ? formatEuro(adrExtra) : '—'}</Td>
                    <Td num style={{ color: colors.textMuted }}>
                      {kpi.rooms_sold != null ? formatN(kpi.rooms_sold) : (s.camere_vendute ? formatN(s.camere_vendute) : '—')}
                    </Td>
                    <Td num style={{ color: colors.textMuted }}>
                      {kpi.inc_fnb != null ? formatPerc(kpi.inc_fnb) : '—'}
                    </Td>
                    <Td num>{kpi.revpar != null ? formatEuro(kpi.revpar) : '—'}</Td>
                    <Td num>{kpi.trevpar != null ? formatEuro(kpi.trevpar) : '—'}</Td>
                    <Td num>{kpi.revenue_total != null ? formatEuro(kpi.revenue_total) : '—'}</Td>
                  </tr>
                )
              })}
              <tr className="ui-riga-totale">
                <Td>TOTALE</Td>
                <Td></Td>
                <CelleAggregato t={totali} />
              </tr>
            </tbody>
          </Table>
          <div className="ui-text-muted" style={{ marginTop: 6 }}>
            ADR F&B e ADR Extra sono € per camera venduta.
          </div>

          <SectionTitle>Per mese</SectionTitle>
          <p className="ui-text-muted" style={{ marginTop: 0 }}>{NOTA_MESI}</p>
          <Table compact>
            <thead>
              <tr>
                <Th>Mese</Th><Th num>Sett.</Th><Th num>Cam.Disp.</Th><Th num>Occup%</Th><Th num>ADR Cam.</Th><Th num>ADR F&B</Th><Th num>ADR Extra</Th>
                <Th num>Cam.Vend.</Th><Th num>Inc.F&B%</Th><Th num>RevPAR</Th><Th num>TrevPAR</Th><Th num>Rev.Totale</Th>
              </tr>
            </thead>
            <tbody>
              {perMese.map(m => (
                <tr key={m.chiave}>
                  <Td>{MESI_IT[m.mese - 1]}</Td><Td num>{m.settimane.length}</Td>
                  <CelleAggregato t={m} />
                </tr>
              ))}
              <tr className="ui-riga-totale">
                <Td>TOTALE</Td><Td num>{tutteLeSettimane.length}</Td>
                <CelleAggregato t={totali} />
              </tr>
            </tbody>
          </Table>
        </>
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 2 — Confronto Actual vs Budget
// ─────────────────────────────────────────────────────────────────────────────
function TabConfronto({ hotel, anno, version }) {
  const avvisi = useAvvisi()
  const [dati, setDati] = useState(null)
  const [modalita, setModalita] = useState('settimanale')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    setLoading(true)
    const ep = modalita === 'mensile'
      ? `/budget/${hotel}/${anno}/confronto/mensile?version=${version}`
      : `/budget/${hotel}/${anno}/confronto?version=${version}`
    api.get(ep)
      .then(r => setDati(r.data))
      .catch(e => { setDati(null); const m = erroreDaSegnalare(e); if (m) avvisi.errore(m) })
      .finally(() => setLoading(false))
  }, [hotel, anno, version, modalita, avvisi])

  const selettore = (
    <div style={{ marginBottom: 16 }}>
      <SegmentedControl
        value={modalita}
        onChange={setModalita}
        options={[{ value: 'settimanale', label: 'Settimanale' }, { value: 'mensile', label: 'Mensile' }]}
      />
    </div>
  )

  if (loading) return <>{selettore}<Loading /></>
  if (!dati) return <>{selettore}<StatoVuoto>Nessun dato disponibile.</StatoVuoto></>

  const righe = modalita === 'mensile' ? dati.mesi : dati.settimane
  const totB  = dati.totali_budget || {}
  const totA  = dati.totali_actual || {}

  // Dati grafico
  const grafici = (dati.settimane || []).map(s => ({
    week_start: s.week_start,
    label: s.week_start ? s.week_start.slice(5) : '',
    budget_occ: s.budget?.occupancy,
    actual_occ: s.actual?.occupancy,
    budget_adr: s.budget?.adr,
    actual_adr: s.actual?.adr,
    budget_rev: s.budget?.revenue_total,
    actual_rev: s.actual?.revenue_total,
  })).filter(g => g.budget_occ != null || g.actual_occ != null)

  const scostPct = (b, a) => (b && a) ? ((a - b) / b * 100) : null
  const scostRev = (totA.revenue_total || 0) - (totB.revenue_total || 0)

  // Sotto-intestazione Bdg/Act: più piccola della riga sopra
  const thSub = { fontSize: 'var(--fs-xs)', fontWeight: 500 }

  return (
    <div>
      {selettore}

      {/* KPI riepilogo */}
      <div className="ui-kpi-row">
        <KpiTile label="Budget Revenue" value={formatEuro(totB.revenue_total)} />
        <KpiTile label="Actual Revenue" value={formatEuro(totA.revenue_total)} />
        <KpiTile label="Scostamento €" value={formatEuro(scostRev)} colore={coloreSegno(scostRev)} />
        <KpiTile label="Scostamento %" value={formatPerc(scostPct(totB.revenue_total, totA.revenue_total))} colore={coloreSegno(scostRev)} />
        <KpiTile label="Budget Camere" value={formatN(totB.rooms_sold)} />
        <KpiTile label="Actual Camere" value={formatN(totA.rooms_sold)} />
      </div>

      {/* Tabella confronto */}
      <Table compact style={{ marginBottom: 20 }}>
        <thead>
          <tr>
            <Th rowSpan={2} style={{ verticalAlign: 'bottom' }}>{modalita === 'mensile' ? 'Mese' : 'Settimana'}</Th>
            <Th center colSpan={2}>Cam. Vend.</Th>
            <Th center colSpan={2}>Occup. %</Th>
            <Th center colSpan={2}>ADR</Th>
            <Th center colSpan={2}>RevPAR</Th>
            <Th center colSpan={2}>Rev. Totale</Th>
            <Th num rowSpan={2} style={{ verticalAlign: 'bottom' }}>Δ%</Th>
          </tr>
          <tr>
            {[0, 1, 2, 3, 4].map(k => (
              <FragmentBdgAct key={k} thSub={thSub} />
            ))}
          </tr>
        </thead>
        <tbody>
          {righe.map((r, i) => {
            const b = r.budget || {}
            const a = r.actual || {}
            const sc = r.scostamento
            const sopra = sc?.sopra_budget
            const pct = sc?.percentuale?.revenue_total
            const haAct = r.dati_disponibili !== false && Object.keys(a).length > 0
            return (
              <tr key={i} className={haAct ? undefined : 'ui-riga-attenuata'}>
                <Td style={{ whiteSpace: 'nowrap' }}>
                  {modalita === 'mensile' ? r.label : labelSettimana(r.week_start)}
                </Td>
                <Td num>{formatN(b.rooms_sold)}</Td>
                <Td num>{haAct ? formatN(a.rooms_sold) : '—'}</Td>
                <Td num>{b.occupancy != null ? formatPerc(b.occupancy) : '—'}</Td>
                <Td num>{haAct ? formatPerc(a.occupancy) : '—'}</Td>
                <Td num>{b.adr != null ? formatEuro(b.adr) : '—'}</Td>
                <Td num>{haAct ? formatEuro(a.adr) : '—'}</Td>
                <Td num>{b.revpar != null ? formatEuro(b.revpar) : '—'}</Td>
                <Td num>{haAct ? formatEuro(a.revpar) : '—'}</Td>
                <Td num>{formatEuro(b.revenue_total)}</Td>
                <Td num>{haAct ? formatEuro(a.revenue_total) : '—'}</Td>
                <Td num>
                  {haAct && pct != null
                    ? <span style={{ color: sopra ? colors.success : colors.danger, fontWeight: 600 }}>
                        {pct > 0 ? '+' : ''}{pct.toFixed(1)}%
                      </span>
                    : '—'}
                </Td>
              </tr>
            )
          })}
        </tbody>
      </Table>

      {/* Grafici */}
      {grafici.length > 0 && modalita === 'settimanale' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Card title="Occupazione %">
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={grafici}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                <YAxis tickFormatter={v => `${v}%`} domain={[0, 100]} width={36} />
                <Tooltip formatter={(v, n) => [v != null ? `${v.toFixed(1)}%` : '—', n]} />
                <Legend />
                {pastReferenceArea(grafici, 'week_start', 'label')}
                <Line dataKey="budget_occ" name="Budget" stroke={COLORE_BUDGET} strokeDasharray="4 4" dot={false} />
                <Line dataKey="actual_occ" name="Actual" stroke={COLORE_ACTUAL} dot={false} strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </Card>
          <Card title="Revenue Totale">
            <ResponsiveContainer width="100%" height={180}>
              <BarChart data={grafici} barCategoryGap="15%">
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                <YAxis tickFormatter={v => `${(v/1000).toFixed(0)}k`} width={40} />
                <Tooltip formatter={v => v != null ? formatEuro(v) : '—'} />
                <Legend />
                {pastReferenceArea(grafici, 'week_start', 'label')}
                <Bar dataKey="budget_rev" name="Budget" fill={COLORE_BUDGET} />
                <Bar dataKey="actual_rev" name="Actual" fill={COLORE_ACTUAL} />
              </BarChart>
            </ResponsiveContainer>
          </Card>
        </div>
      )}
    </div>
  )
}

// Coppia di sotto-intestazioni Bdg | Act per una colonna raggruppata
function FragmentBdgAct({ thSub }) {
  return (<><Th num style={thSub}>Bdg</Th><Th num style={thSub}>Act</Th></>)
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 3 — Proiezione Fine Stagione
// ─────────────────────────────────────────────────────────────────────────────
// Fonte del valore di ogni settimana (vedi _proiezione_hotel in budget.py)
const FONTE_SETTIMANA = {
  consuntivo: { label: 'Consuntivo', tono: 'ok' },
  in_corso:   { label: 'In corso',   tono: 'info' },
  previsione: { label: 'Previsione', tono: 'info' },
  otb:        { label: 'OTB',        tono: 'neutral' },
  budget:     { label: 'Budget',     tono: 'neutral' },
}
const titoloFonte = (r) => {
  if (r.tipo === 'previsione' || r.tipo === 'in_corso') {
    const corr = r.correttivo_pct ? `, correttivo ${r.correttivo_pct > 0 ? '+' : ''}${r.correttivo_pct}%` : ''
    return `OTB + vendite attese dallo storico: ${r.anticipo_giorni} giorni all'arrivo, ${r.n_riferimento} settimane di riferimento${corr}`
  }
  if (r.tipo === 'otb') return 'Settimana in corso senza storico: prenotato attuale'
  if (r.tipo === 'budget') return 'Nessun OTB o storico disponibile: si usa il budget'
  return 'Dati Revenue definitivi'
}

// Somme delle settimane di proiezione. OTB solo delle settimane non chiuse, come nella tabella settimanale.
function aggregaProiezione(righe) {
  const t = { budget: 0, otb: null, valore: 0, chiuse: 0 }
  for (const r of righe) {
    t.budget += r.budget?.revenue_total || 0
    t.valore += r.actual_o_proiezione?.revenue_total || 0
    if (r.tipo === 'consuntivo') t.chiuse += 1
    else if (r.otb != null) t.otb = (t.otb || 0) + (r.otb.revenue_total || 0)
  }
  return { ...t, delta: t.valore - t.budget }
}

function RigaMeseProiezione({ etichetta, n, t, className }) {
  return (
    <tr className={className}>
      <Td>{etichetta}</Td>
      <Td num>{t.chiuse} su {n}</Td>
      <Td num>{formatEuro(t.budget)}</Td>
      <Td num>{t.otb != null ? formatEuro(t.otb) : '—'}</Td>
      <Td num>{formatEuro(t.valore)}</Td>
      <Td num style={className ? undefined : { color: coloreSegno(t.delta) }}>{conSegno(t.delta, formatEuro)}</Td>
    </tr>
  )
}

function TabProiezione({ hotel, anno, version }) {
  const avvisi = useAvvisi()
  const [dati, setDati] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    setLoading(true)
    api.get(`/budget/${hotel}/${anno}/proiezione?version=${version}`)
      .then(r => setDati(r.data))
      .catch(e => { setDati(null); const m = erroreDaSegnalare(e); if (m) avvisi.errore(m) })
      .finally(() => setLoading(false))
  }, [hotel, anno, version, avvisi])

  if (loading) return <Loading />
  if (!dati) return <StatoVuoto>Nessun budget inserito per questo hotel/anno.</StatoVuoto>

  const bud = dati.stagione_budget_totale || {}
  const proj = dati.stagione_proiezione || {}
  const scostRev = (proj.revenue_total || 0) - (bud.revenue_total || 0)
  const scostPct = bud.revenue_total ? (scostRev / bud.revenue_total * 100) : null
  const trend = TREND[dati.trend] ?? { label: dati.trend, colore: colors.textMuted, tono: 'neutral' }
  const pct = dati.pct_stagione_completata || 0
  const dettaglio = dati.dettaglio || []
  const mesi = perMeseContabile(dettaglio, r => r.week_start).map(m => ({ ...m, ...aggregaProiezione(m.settimane) }))
  const totaleMesi = aggregaProiezione(dettaglio)

  return (
    <div>
      {/* Riepilogo principale */}
      <Card style={{ marginBottom: 20 }}>
        <div style={{ display: 'flex', gap: 32, flexWrap: 'wrap', alignItems: 'flex-start' }}>
          <div>
            <div className="ui-text-muted">Budget totale stagione</div>
            <div className="ui-num" style={{ fontWeight: 700, fontSize: 'var(--fs-xxl)' }}>{formatEuro(bud.revenue_total)}</div>
          </div>
          <div>
            <div className="ui-text-muted">Proiezione fine stagione</div>
            <div className="ui-num" style={{ fontWeight: 700, fontSize: 'var(--fs-xxl)', color: trend.colore }}>
              {formatEuro(proj.revenue_total)}
            </div>
          </div>
          <div>
            <div className="ui-text-muted">OTB attuale (prenotato)</div>
            <div className="ui-num" style={{ fontWeight: 700, fontSize: 'var(--fs-xl)' }}>
              {formatEuro(dati.stagione_otb?.revenue_total)}
            </div>
          </div>
          <div>
            <div className="ui-text-muted">Scostamento</div>
            <div className="ui-num" style={{ fontWeight: 700, fontSize: 'var(--fs-xl)', color: trend.colore }}>
              {scostRev > 0 ? '+' : ''}{formatEuro(scostRev)}
              {scostPct != null && ` (${scostPct > 0 ? '+' : ''}${scostPct.toFixed(1)}%)`}
            </div>
          </div>
          <Badge tono={trend.tono} style={{ alignSelf: 'center', fontSize: 'var(--fs-base)', padding: '4px 12px' }}>
            {trend.label}
          </Badge>
        </div>

        {/* Barra avanzamento */}
        <div style={{ marginTop: 16 }}>
          <div className="ui-text-muted" style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
            <span>{dati.settimane_completate} settimane chiuse su {dati.settimane_totali}</span>
            <span className="ui-num">{pct.toFixed(0)}%</span>
          </div>
          <div style={{ background: colors.border, borderRadius: 4, height: 10, overflow: 'hidden' }}>
            <div style={{ width: `${pct}%`, height: '100%', background: trend.colore, transition: 'width 0.5s' }} />
          </div>
        </div>
      </Card>

      <div className="ui-text-muted" style={{ marginBottom: 12 }}>
        <div style={{ float: 'right', marginLeft: 12 }}><SpiegazionePrevisione /></div>
        {dati.snapshot_otb
          ? <>Prenotato al {formatData(dati.snapshot_otb)}. </>
          : <>Nessun dato Revenue per il {anno}: tutte le settimane usano il budget. </>}
        {dati.anni_storico?.length
          ? <>Settimane future: prenotato + vendite attese in base all'andamento del {dati.anni_storico.join(' e ')} alla stessa distanza dall'arrivo.</>
          : dati.snapshot_otb && <>Nessuno storico degli anni precedenti: le settimane future usano il budget.</>}
        {dati.correttivi?.length > 0 && (
          <div style={{ color: colors.accent, marginTop: 4 }}>
            Correttivi sulle vendite attese:{' '}
            {dati.correttivi.map(c => `${c.mese ? MESI_IT[c.mese - 1] : 'stagione'} ${c.correttivo_pct > 0 ? '+' : ''}${c.correttivo_pct}%`).join(', ')}
            {' '}(HotelOS v5 → Budget → Previsione)
          </div>
        )}
      </div>

      {/* KPI budget → proiezione */}
      <div className="ui-kpi-row">
        <KpiTile label="Cam. Vend. Budget" value={formatN(bud.rooms_sold)} sub={`→ ${formatN(proj.rooms_sold)}`} minWidth={170} />
        <KpiTile label="Rev. Camere Budget" value={formatEuro(bud.revenue_rooms)} sub={`→ ${formatEuro(proj.revenue_rooms)}`} minWidth={170} />
        <KpiTile label="Rev. F&B Budget" value={formatEuro(bud.revenue_fnb)} sub={`→ ${formatEuro(proj.revenue_fnb)}`} minWidth={170} />
      </div>

      <SectionTitle>Per mese</SectionTitle>
      <p className="ui-text-muted" style={{ marginTop: 0 }}>{NOTA_MESI}</p>
      <Table compact style={{ marginBottom: 20 }}>
        <thead>
          <tr>
            <Th>Mese</Th><Th num>Settimane chiuse</Th><Th num>Budget</Th><Th num>OTB</Th><Th num>Consuntivo / Proiezione</Th><Th num>Δ€ vs budget</Th>
          </tr>
        </thead>
        <tbody>
          {mesi.map(m => <RigaMeseProiezione key={m.chiave} etichetta={MESI_IT[m.mese - 1]} n={m.settimane.length} t={m} />)}
          <RigaMeseProiezione etichetta="TOTALE" n={dettaglio.length} t={totaleMesi} className="ui-riga-totale" />
        </tbody>
      </Table>

      <SectionTitle>Per settimana</SectionTitle>
      <Table compact>
        <thead>
          <tr>
            <Th>Settimana</Th>
            <Th>Fonte</Th>
            <Th num>Budget</Th>
            <Th num>OTB</Th>
            <Th num>Consuntivo / Proiezione</Th>
            <Th num>Δ€ vs budget</Th>
          </tr>
        </thead>
        <tbody>
          {dettaglio.map((r, i) => {
            const bRev = r.budget?.revenue_total
            const aRev = r.actual_o_proiezione?.revenue_total
            const delta = (bRev != null && aRev != null) ? aRev - bRev : null
            return (
              <tr key={i} className={r.tipo === 'consuntivo' ? 'ui-riga-ok' : undefined}>
                <Td>{labelSettimana(r.week_start)}</Td>
                <Td>
                  <span title={titoloFonte(r)}>
                    <Badge tono={FONTE_SETTIMANA[r.tipo]?.tono ?? 'neutral'}>{FONTE_SETTIMANA[r.tipo]?.label ?? r.tipo}</Badge>
                  </span>
                </Td>
                <Td num>{formatEuro(bRev)}</Td>
                <Td num>{r.tipo === 'consuntivo' || r.otb == null ? '—' : formatEuro(r.otb.revenue_total)}</Td>
                <Td num>{formatEuro(aRev)}</Td>
                <Td num style={{ color: coloreSegno(delta) }}>{conSegno(delta, formatEuro)}</Td>
              </tr>
            )
          })}
        </tbody>
      </Table>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 4 — Budget Gruppo
// ─────────────────────────────────────────────────────────────────────────────
function TabGruppo({ anno, version }) {
  const avvisi = useAvvisi()
  const [conf, setConf] = useState(null)
  const [proj, setProj] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    setLoading(true)
    Promise.all([
      api.get(`/budget/gruppo/${anno}/confronto?version=${version}`),
      api.get(`/budget/gruppo/${anno}/proiezione?version=${version}`),
    ]).then(([r1, r2]) => {
      setConf(r1.data)
      setProj(r2.data)
    }).catch(e => { const m = erroreDaSegnalare(e); if (m) avvisi.errore(m) }).finally(() => setLoading(false))
  }, [anno, version, avvisi])

  if (loading) return <Loading />
  if (!conf) return <StatoVuoto>Nessun dato di gruppo disponibile.</StatoVuoto>

  const ristoranti = conf.ristoranti || []
  const budHotel = conf.hotel?.reduce((s, h) => s + (h.budget?.revenue_total || 0), 0)
  const actHotel = conf.hotel?.reduce((s, h) => s + (h.actual?.revenue_total || 0), 0)
  const projHotel = proj?.proiezione_gruppo_revenue
  const budGruppo = budHotel + ristoranti.reduce((s, r) => s + r.budget, 0)
  const actGruppo = actHotel + ristoranti.reduce((s, r) => s + r.consuntivo, 0)
  const projGruppo = projHotel != null ? projHotel + ristoranti.reduce((s, r) => s + r.proiezione, 0) : null
  // Hotel: actual − budget. Ristoranti: solo settimane chiuse (nessun OTB sulle settimane future).
  const scHotel = conf.hotel?.length ? actHotel - budHotel : null
  const scRistoranti = ristoranti.some(r => r.scostamento != null)
    ? ristoranti.reduce((s, r) => s + (r.scostamento || 0), 0) : null
  const scGruppo = scHotel == null && scRistoranti == null ? null : (scHotel || 0) + (scRistoranti || 0)
  const budConfronto = budHotel + ristoranti.reduce((s, r) => s + r.budget_confrontabile, 0)
  const scGruppoPct = scGruppo != null && budConfronto ? scGruppo / budConfronto * 100 : null
  const datiGrafico = [
    ...(conf.hotel || []),
    ...ristoranti.map(r => ({
      hotel_code: r.struttura_code,
      budget: { revenue_total: r.budget },
      actual: { revenue_total: r.consuntivo },
    })),
  ]

  return (
    <div>
      <div className="ui-kpi-row">
        <KpiTile label="Budget Gruppo" value={formatEuro(budGruppo)} minWidth={180} />
        <KpiTile label="Actual Gruppo" value={formatEuro(actGruppo)} minWidth={180} />
        <KpiTile label="Proiezione Gruppo" value={formatEuro(projGruppo)} minWidth={180} />
      </div>

      <Table style={{ marginBottom: 20 }}>
        <thead>
          <tr>
            <Th>Struttura</Th>
            <Th num>Budget Rev.</Th>
            <Th num>Actual Rev.</Th>
            <Th num>Scostamento €</Th>
            <Th num>Scostamento %</Th>
            <Th num>OTB</Th>
            <Th num>Proiezione</Th>
          </tr>
        </thead>
        <tbody>
          {(conf.hotel || []).map((h, i) => {
            const bRev = h.budget?.revenue_total
            const aRev = h.actual?.revenue_total
            const sc = aRev != null && bRev != null ? aRev - bRev : null
            const scPct = sc != null && bRev ? (sc / bRev * 100) : null
            const projH = proj?.hotel?.find(p => p.hotel_code === h.hotel_code)
            return (
              <tr key={i}>
                <Td>
                  <HotelTag code={h.hotel_code} />{' '}
                  <span className="ui-text-muted">{h.hotel_name}</span>
                </Td>
                <Td num>{formatEuro(bRev)}</Td>
                <Td num>{aRev != null ? formatEuro(aRev) : '—'}</Td>
                <Td num style={{ color: coloreSegno(sc) }}>{conSegno(sc, formatEuro)}</Td>
                <Td num style={{ color: coloreSegno(scPct) }}>{conSegno(scPct, v => `${v.toFixed(1)}%`)}</Td>
                <Td num>{projH?.snapshot_otb ? formatEuro(projH.otb) : '—'}</Td>
                <Td num>{projH ? formatEuro(projH.proiezione) : '—'}</Td>
              </tr>
            )
          })}
          {ristoranti.length > 0 && (
            <>
              <tr className="ui-riga-subtotale">
                <Td>Totale hotel</Td>
                <Td num>{formatEuro(budHotel)}</Td>
                <Td num>{formatEuro(actHotel)}</Td>
                <Td num>{conSegno(scHotel, formatEuro)}</Td>
                <Td num>{conSegno(scHotel != null && budHotel ? scHotel / budHotel * 100 : null, v => `${v.toFixed(1)}%`)}</Td>
                <Td num>—</Td>
                <Td num>{formatEuro(projHotel)}</Td>
              </tr>
              {ristoranti.map(r => (
                <tr key={r.struttura_code}>
                  <Td>
                    <HotelTag code={r.struttura_code} />{' '}
                    <span className="ui-text-muted">{r.nome}</span>
                  </Td>
                  <Td num>{formatEuro(r.budget)}</Td>
                  <Td num>{formatEuro(r.consuntivo)}</Td>
                  <Td num style={{ color: coloreSegno(r.scostamento) }}>{conSegno(r.scostamento, formatEuro)}</Td>
                  <Td num style={{ color: coloreSegno(r.scostamento_pct) }}>
                    {conSegno(r.scostamento_pct != null ? r.scostamento_pct * 100 : null, v => `${v.toFixed(1)}%`)}
                  </Td>
                  <Td num>—</Td>
                  <Td num>{formatEuro(r.proiezione)}</Td>
                </tr>
              ))}
              <tr className="ui-riga-totale">
                <Td>Totale gruppo</Td>
                <Td num>{formatEuro(budGruppo)}</Td>
                <Td num>{formatEuro(actGruppo)}</Td>
                <Td num>{conSegno(scGruppo, formatEuro)}</Td>
                <Td num>{conSegno(scGruppoPct, v => `${v.toFixed(1)}%`)}</Td>
                <Td num>—</Td>
                <Td num>{formatEuro(projGruppo)}</Td>
              </tr>
            </>
          )}
        </tbody>
      </Table>
      {ristoranti.length > 0 && (
        <p className="ui-text-muted" style={{ marginTop: -12, marginBottom: 20 }}>
          Ristoranti: consuntivo dai corrispettivi inseriti a mano. Scostamento sulle settimane chiuse;
          finché non ce ne sono, actual − budget come per gli hotel.
          Occupazione, ADR e RevPAR restano calcolati solo sugli hotel.
        </p>
      )}

      {/* Grafico comparativo revenue per struttura */}
      {datiGrafico.length > 0 && (
        <Card title="Revenue — Budget vs Actual per struttura">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={datiGrafico} margin={{ left: 0, right: 20 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="hotel_code" tick={{ fontSize: 12 }} />
              <YAxis tickFormatter={v => `${(v/1000).toFixed(0)}k`} width={42} />
              <Tooltip formatter={v => v != null ? formatEuro(v) : '—'} />
              <Legend />
              <Bar dataKey="budget.revenue_total" name="Budget" fill={COLORE_BUDGET} />
              <Bar dataKey="actual.revenue_total" name="Actual" fill={COLORE_ACTUAL} />
            </BarChart>
          </ResponsiveContainer>
        </Card>
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Componente principale
// ─────────────────────────────────────────────────────────────────────────────
export default function Budget() {
  const [hotel, setHotel] = useState('DPH')
  const [anno, setAnno] = useState(2026)
  const [version, setVersion] = useState('v1')
  const [tab, setTab] = useState('inserimento')

  const anniDisponibili = [2025, 2026, 2027]
  const isRistorante = hotel in RISTORANTI_NOMI
  // I ristoranti si compilano nella loro scheda: Inserimento Budget resta solo per gli hotel
  const cambiaTab = (id) => {
    if (id === 'inserimento' && isRistorante) setHotel('DPH')
    setTab(id)
  }
  const opzioniStruttura = [
    ...HOTEL_CODES.map(c => ({ value: c, label: HOTEL_NOMI[c] })),
    ...(tab === 'confronto' || tab === 'proiezione'
      ? Object.entries(RISTORANTI_NOMI).map(([value, label]) => ({ value, label })) : []),
  ]
  const tabs = [
    { id: 'inserimento', label: 'Inserimento Budget' },
    { id: 'confronto', label: 'Confronto Actual vs Budget' },
    { id: 'proiezione', label: 'Proiezione Fine Stagione' },
    { id: 'gruppo', label: 'Budget Gruppo' },
    { id: 'ristoranti', label: 'Ristoranti' },
  ]

  return (
    <div>
      {/* Selettori hotel / anno / versione nell'intestazione */}
      <PageHeader title="Budget">
        {tab !== 'gruppo' && tab !== 'ristoranti' && (
          <SegmentedControl
            value={hotel}
            onChange={setHotel}
            options={opzioniStruttura}
          />
        )}
        <Select value={anno} onChange={e => setAnno(Number(e.target.value))} aria-label="Anno">
          {anniDisponibili.map(a => <option key={a} value={a}>{a}</option>)}
        </Select>
        {tab !== 'inserimento' && (
          <Select value={version} onChange={e => setVersion(e.target.value)} aria-label="Versione">
            <option value="v1">Versione v1</option>
            <option value="v2">Versione v2</option>
          </Select>
        )}
      </PageHeader>

      <Tabs tabs={tabs} value={tab} onChange={cambiaTab} />

      {tab === 'inserimento' && (
        <TabInserimento hotel={hotel} anno={anno} version={version} onVersionChange={setVersion} />
      )}
      {tab === 'confronto' && (isRistorante
        ? <ConfrontoRistorante codice={hotel} anno={anno} version={version} />
        : <TabConfronto hotel={hotel} anno={anno} version={version} />
      )}
      {tab === 'proiezione' && (isRistorante
        ? <ProiezioneRistorante codice={hotel} anno={anno} version={version} />
        : <TabProiezione hotel={hotel} anno={anno} version={version} />
      )}
      {tab === 'gruppo' && (
        <TabGruppo anno={anno} version={version} />
      )}
      {tab === 'ristoranti' && (
        <TabRistoranti anno={anno} version={version} />
      )}
    </div>
  )
}
