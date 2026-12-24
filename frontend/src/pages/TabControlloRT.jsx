import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'
import { formatEuro, mostraErrore, erroreDaSegnalare } from '../utils/format'
import { URL_CORRISPETTIVI_V5, fmtD, giornoSettimana } from '../utils/corrispettiviHelpers'
import { Badge, Loading, Messaggio, NavMese, Table, Td, Th, useAvvisi } from '../components/ui'
import { colors } from '../styles/tokens.js'

const VUOTO = <span style={{ color: colors.borderStrong }}>—</span>

// ── Tab Controllo RT ──────────────────────────────────────────────────────────

export default function TabControlloRT() {
  const oggi = new Date()
  const [mese, setMese] = useState(oggi.getMonth() + 1)
  const [anno, setAnno] = useState(oggi.getFullYear())
  const [dati, setDati] = useState(null)
  const [caricamento, setCaricamento] = useState(false)
  const [errore, setErrore] = useState('')
  const avvisi = useAvvisi()
  const [riepilogoStagione, setRiepilogoStagione] = useState(null)

  const carica = useCallback(async () => {
    setCaricamento(true)
    setErrore('')
    try {
      const r = await api.get(`/corrispettivi/rt-chiusure?mese=${mese}&anno=${anno}`)
      setDati(r.data)
    } catch (e) {
      setErrore(mostraErrore(e))
    } finally {
      setCaricamento(false)
    }
  }, [mese, anno])

  useEffect(() => { carica() }, [carica])

  // Somma stagione (RT vs PMS su tutto il periodo operativo): riletta solo al cambio anno,
  // non ad ogni mese — la somma mese invece si ricava client-side da `dati.giorni` già caricato.
  useEffect(() => {
    api.get(`/corrispettivi/rt-chiusure/riepilogo-stagione?anno=${anno}`)
      .then(r => setRiepilogoStagione(r.data))
      .catch(e => { setRiepilogoStagione(null); const m = erroreDaSegnalare(e); if (m) avvisi.errore(m) })
  }, [anno, avvisi])

  const sommaMese = dati?.giorni ? {
    RT1: dati.giorni.reduce((s, g) => s + (g.rt1.delta ?? 0), 0),
    RT2: dati.giorni.reduce((s, g) => s + (g.rt2.delta ?? 0), 0),
  } : null

  // Totale Inserimenti da Menu (solo RT1) — quanto incasso extra-Welcome è stato dichiarato
  const menuMese = dati?.giorni
    ? dati.giorni.reduce((s, g) => s + (g.rt1.rt?.menu_diretto ?? 0), 0)
    : null

  const cambiaMese = ({ anno: a, mese: m }) => { setAnno(a); setMese(m) }

  const fmtDelta = (delta) => {
    if (delta === null) return { label: '—', color: colors.textSubtle }
    if (Math.abs(delta) <= 0.01) return { label: '✓', color: colors.success }
    return { label: `${delta > 0 ? '+' : ''}${formatEuro(delta)}`, color: delta > 0 ? colors.success : colors.danger }
  }

  // Come fmtDelta ma mostra sempre l'importo (anche se trascurabile): per una somma
  // cumulata su mese/stagione l'utente vuole vedere il residuo netto, non solo un ✓.
  const fmtSomma = (v) => {
    if (v === null || v === undefined) return { label: '—', color: colors.textSubtle }
    const color = Math.abs(v) <= 0.01 ? colors.success : v > 0 ? colors.success : colors.danger
    return { label: `${v > 0 ? '+' : ''}${formatEuro(v)}`, color }
  }

  const rigaRiepilogo = { display: 'flex', gap: '6px 24px', flexWrap: 'wrap', alignItems: 'baseline', marginBottom: 12, fontSize: 'var(--fs-sm)', color: colors.textMuted }

  return (
    <div>
      <Messaggio tipo="info">
        Dal 24/12/2026 le chiusure RT si importano e si correggono in <strong>HotelOS v5</strong>; qui resta la consultazione.{' '}
        <a href={`${URL_CORRISPETTIVI_V5}/rt`} target="_blank" rel="noopener noreferrer">Apri il Controllo RT in HotelOS v5</a>
      </Messaggio>
      <div>

        {/* Navigazione mese + badge */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, flexWrap: 'wrap' }}>
          <NavMese anno={anno} mese={mese} onChange={cambiaMese} />

          {dati && (
            <Badge tono={dati.n_differenze > 0 ? 'err' : 'ok'} style={{ fontSize: 'var(--fs-sm)', padding: '3px 10px' }}>
              {dati.n_differenze === 0
                ? 'Nessuna differenza'
                : `${dati.n_differenze} giorn${dati.n_differenze === 1 ? 'o' : 'i'} con differenza`}
            </Badge>
          )}
        </div>

        {/* Somma differenze mese/stagione: verifica se si compensano nel tempo o c'è un bias */}
        {(sommaMese || riepilogoStagione) && (
          <div style={rigaRiepilogo}>
            <span style={{ fontWeight: 600 }}>Somma differenze (RT − PMS):</span>
            {sommaMese && (
              <span className="ui-num">
                Mese:{' '}
                <strong style={{ color: fmtSomma(sommaMese.RT1).color }}>RT1 {fmtSomma(sommaMese.RT1).label}</strong>
                {' · '}
                <strong style={{ color: fmtSomma(sommaMese.RT2).color }}>RT2 {fmtSomma(sommaMese.RT2).label}</strong>
              </span>
            )}
            {riepilogoStagione && (
              <span className="ui-num">
                Stagione ({fmtD(riepilogoStagione.RT1?.da || riepilogoStagione.RT2?.da)}–{fmtD(riepilogoStagione.RT1?.a || riepilogoStagione.RT2?.a)}):{' '}
                {riepilogoStagione.RT1 && (
                  <strong style={{ color: fmtSomma(riepilogoStagione.RT1.somma_differenza).color }}>
                    RT1 {fmtSomma(riepilogoStagione.RT1.somma_differenza).label}
                    <span style={{ fontWeight: 400, color: colors.textSubtle }}> ({riepilogoStagione.RT1.giorni_con_rt} gg)</span>
                  </strong>
                )}
                {riepilogoStagione.RT1 && riepilogoStagione.RT2 && ' · '}
                {riepilogoStagione.RT2 && (
                  <strong style={{ color: fmtSomma(riepilogoStagione.RT2.somma_differenza).color }}>
                    RT2 {fmtSomma(riepilogoStagione.RT2.somma_differenza).label}
                    <span style={{ fontWeight: 400, color: colors.textSubtle }}> ({riepilogoStagione.RT2.giorni_con_rt} gg)</span>
                  </strong>
                )}
              </span>
            )}
          </div>
        )}

        {/* Totale Inserimenti da Menu (solo RT1): quanto incasso extra-Welcome dichiarato */}
        {((menuMese ?? 0) > 0 || (riepilogoStagione?.RT1?.somma_menu ?? 0) > 0) && (
          <div style={rigaRiepilogo}>
            <span style={{ fontWeight: 600 }}>Inserimenti da Menu (RT1):</span>
            {menuMese != null && (
              <span className="ui-num">Mese: <strong style={{ color: colors.infoText }}>{formatEuro(menuMese)}</strong></span>
            )}
            {riepilogoStagione?.RT1 && (
              <span className="ui-num">
                Stagione ({fmtD(riepilogoStagione.RT1.da)}–{fmtD(riepilogoStagione.RT1.a)}):{' '}
                <strong style={{ color: colors.infoText }}>{formatEuro(riepilogoStagione.RT1.somma_menu)}</strong>
              </span>
            )}
          </div>
        )}

        {caricamento && <Loading />}
        <Messaggio tipo="err">{errore}</Messaggio>

        {dati && (
          <>
            <Table compact minWidth={680}>
              <thead>
                <tr>
                  <Th rowSpan={2} style={{ verticalAlign: 'bottom' }}>Data</Th>
                  <Th center gruppo colSpan={3}>RT1 — DPH + CLB</Th>
                  <Th center gruppo colSpan={3}>RT2 — INT</Th>
                </tr>
                <tr className="sub">
                  <Th num gruppo>Chiusura RT</Th><Th num>PMS gestionale</Th><Th num>Δ</Th>
                  <Th num gruppo>Chiusura RT</Th><Th num>PMS gestionale</Th><Th num>Δ</Th>
                </tr>
              </thead>
              <tbody>
                {dati.giorni.length === 0 && (
                  <tr><Td colSpan={7} center muted style={{ padding: 40 }}>Nessun dato per questo mese</Td></tr>
                )}
                {dati.giorni.map(g => {
                  const d1 = fmtDelta(g.rt1.delta)
                  const d2 = fmtDelta(g.rt2.delta)
                  const hasDiff = (g.rt1.delta !== null && Math.abs(g.rt1.delta) > 0.01)
                                || (g.rt2.delta !== null && Math.abs(g.rt2.delta) > 0.01)
                  return (
                    <tr
                      key={g.data}
                      className={hasDiff ? 'ui-riga-errore' : undefined}
                    >
                      <Td style={{ fontWeight: 600, whiteSpace: 'nowrap' }}>
                        {giornoSettimana(g.data)} {fmtD(g.data)}
                      </Td>
                      {/* RT1 */}
                      <Td num gruppo>
                        {g.rt1.rt ? formatEuro(g.rt1.rt.totale_giorno) : VUOTO}
                        {g.rt1.rt?.n1_non_quadra && (
                          <span title={`Tassa di soggiorno (esente N1: ${formatEuro(g.rt1.rt.esente_n1)}) non multiplo di 0,50 € — verifica i conti (RT1 condivide Du Parc 2,50€ e Club 2,00€)`} style={{ marginLeft: 4, cursor: 'help' }}>⚠️</span>
                        )}
                      </Td>
                      <Td num>{g.rt1.pms.totale > 0 ? formatEuro(g.rt1.pms.totale) : VUOTO}</Td>
                      <Td num style={{ color: d1.color, fontWeight: 700 }}>{d1.label}</Td>
                      {/* RT2 */}
                      <Td num gruppo>
                        {g.rt2.rt ? formatEuro(g.rt2.rt.totale_giorno) : VUOTO}
                        {g.rt2.rt?.n1_non_quadra && (
                          <span title={`Tassa di soggiorno (esente N1: ${formatEuro(g.rt2.rt.esente_n1)}) non multiplo di 2,00 € — verifica i conti`} style={{ marginLeft: 4, cursor: 'help' }}>⚠️</span>
                        )}
                      </Td>
                      <Td num>{g.rt2.pms.totale > 0 ? formatEuro(g.rt2.pms.totale) : VUOTO}</Td>
                      <Td num style={{ color: d2.color, fontWeight: 700 }}>{d2.label}</Td>
                    </tr>
                  )
                })}
              </tbody>
            </Table>
          </>
        )}
      </div>
    </div>
  )
}
