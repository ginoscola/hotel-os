import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'
import { formatEuro, mostraErrore } from '../utils/format'
import { URL_CORRISPETTIVI_V5, isAdmin, fmtD, meseNome } from '../utils/corrispettiviHelpers'
import {
  Card, Field, Loading, Messaggio, Select, Table, Td, Th,
} from '../components/ui'
import { colors } from '../styles/tokens.js'
import UsciteContanti from './tesoreria/UsciteContanti.jsx'

const annoCorrente = new Date().getFullYear()

const TIPI = [
  ['versamento', 'Versamento in banca', colors.danger],
  ['rettifica', 'Rettifica (± contante)', colors.warning],
  ['saldo_iniziale', 'Saldo iniziale', colors.info],
]
const tipoLabel = t => (TIPI.find(x => x[0] === t) || [t, t])[1]
const tipoColore = t => (TIPI.find(x => x[0] === t) || [t, t, colors.textMuted])[2]

export default function TabCassa() {
  const [anno, setAnno] = useState(annoCorrente)
  const [riep, setRiep] = useState(null)
  const [movimenti, setMovimenti] = useState([])
  const [loading, setLoading] = useState(false)
  const [errore, setErrore] = useState(null)
  const admin = isAdmin()

  const carica = useCallback(async () => {
    setLoading(true)
    setErrore(null)
    try {
      const [r, m] = await Promise.all([
        api.get('/corrispettivi/cassa/riepilogo', { params: { anno } }),
        api.get('/corrispettivi/cassa/movimenti', { params: { anno } }),
      ])
      setRiep(r.data)
      setMovimenti(m.data)
    } catch (e) {
      setErrore(mostraErrore(e, 'Errore nel caricamento'))
    } finally {
      setLoading(false)
    }
  }, [anno])

  useEffect(() => { carica() }, [carica])

  const t = riep?.totali || {}
  // Dal più recente in alto al più vecchio in fondo (il saldo iniziale resta ultimo).
  const movimentiOrdinati = [...movimenti].sort(
    (a, b) => b.data.localeCompare(a.data) || b.id - a.id
  )
  const vuoto = <span style={{ color: colors.borderStrong }}>—</span>

  return (
    <div>
      <Messaggio tipo="info">
        Dal 24/12/2026 i movimenti di Cassa si inseriscono in <strong>HotelOS v5</strong>; qui resta la consultazione.{' '}
        <a href={`${URL_CORRISPETTIVI_V5}/cassa`} target="_blank" rel="noopener noreferrer">Apri la Cassa in HotelOS v5</a>
      </Messaggio>
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 16, marginBottom: 20, flexWrap: 'wrap' }}>
        <Field label="Anno">
          <Select value={anno} onChange={e => setAnno(Number(e.target.value))}>
            {[2024, 2025, 2026, 2027].map(a => <option key={a} value={a}>{a}</option>)}
          </Select>
        </Field>
      </div>

      {loading && <Loading />}
      <Messaggio tipo="err" onChiudi={() => setErrore(null)}>{errore}</Messaggio>

      {!loading && riep && (
        <>
          {/* Card saldo corrente */}
          <div style={{
            background: 'linear-gradient(135deg, var(--color-primary), var(--color-primary-light))', color: '#fff',
            borderRadius: 12, padding: 24, marginBottom: 24, maxWidth: 480, boxShadow: 'var(--shadow-card)',
          }}>
            <div style={{ fontSize: 'var(--fs-sm)', opacity: 0.85, marginBottom: 4 }}>
              Cassa contante disponibile {anno}
            </div>
            <div className="ui-num" style={{ fontSize: 32, fontWeight: 800, letterSpacing: '-0.5px' }}>
              {formatEuro(riep.saldo_corrente)}
            </div>
            <div style={{ fontSize: 'var(--fs-xs)', opacity: 0.8, marginTop: 8 }}>
              {riep.saldo_iniziale
                ? `Saldo iniziale ${formatEuro(riep.saldo_iniziale.importo)} al 1° ${meseNome(new Date(riep.saldo_iniziale.data).getMonth() + 1)} ${new Date(riep.saldo_iniziale.data).getFullYear()}`
                : 'Nessun saldo iniziale impostato — il progressivo parte da 0'}
            </div>
            <div style={{ fontSize: 'var(--fs-xs)', opacity: 0.8, marginTop: 4 }}>
              + {formatEuro(t.contante_incassato || 0)} incassato · − {formatEuro(t.versamenti || 0)} versato
              {t.rettifiche ? ` · ${t.rettifiche > 0 ? '+' : '−'} ${formatEuro(Math.abs(t.rettifiche))} rettifiche` : ''}
            </div>
          </div>

          {/* Tabella mensile */}
          <Card title="Movimento cassa per mese" style={{ marginBottom: 24 }}>
            {riep.mesi.length === 0 ? (
              <p className="ui-text-muted" style={{ fontStyle: 'italic' }}>Nessun dato per l'anno {anno}.</p>
            ) : (
              <Table compact minWidth={520}>
                <thead>
                  <tr>
                    <Th>Mese</Th>
                    <Th num>Contante incassato</Th>
                    <Th num>Versamenti</Th>
                    <Th num>Rettifiche</Th>
                    <Th num tot>Saldo fine mese</Th>
                  </tr>
                </thead>
                <tbody>
                  {riep.mesi.map(m => (
                    <tr key={m.mese}>
                      <Td>{meseNome(m.mese)}</Td>
                      <Td num>{formatEuro(m.contante_incassato)}</Td>
                      <Td num style={{ color: m.versamenti ? colors.danger : undefined }}>
                        {m.versamenti ? '− ' + formatEuro(m.versamenti) : vuoto}
                      </Td>
                      <Td num style={{ color: m.rettifiche ? colors.warning : undefined }}>
                        {m.rettifiche ? (m.rettifiche > 0 ? '+ ' : '− ') + formatEuro(Math.abs(m.rettifiche)) : vuoto}
                      </Td>
                      <Td num tot style={{ fontWeight: 700 }}>{formatEuro(m.saldo_fine_mese)}</Td>
                    </tr>
                  ))}
                  <tr className="ui-riga-totale">
                    <Td>TOTALE</Td>
                    <Td num>{formatEuro(t.contante_incassato || 0)}</Td>
                    <Td num>− {formatEuro(t.versamenti || 0)}</Td>
                    <Td num>{(t.rettifiche || 0) >= 0 ? '+ ' : '− '}{formatEuro(Math.abs(t.rettifiche || 0))}</Td>
                    <Td num tot style={{ fontWeight: 800 }}>{formatEuro(riep.saldo_corrente)}</Td>
                  </tr>
                </tbody>
              </Table>
            )}
            <p className="ui-text-muted" style={{ marginTop: 12, marginBottom: 0, fontStyle: 'italic', fontSize: 'var(--fs-xs)' }}>
              «Contante incassato» = riga Contante della tab Tipo Incasso (DPH/CLB/INT + MMS/BON).
              Include l'eventuale tassa di soggiorno pagata in contanti (denaro fisicamente in cassa,
              da girare al Comune).
            </p>
          </Card>

          {/* Movimenti: sola lettura, si modificano in HotelOS v5 */}
          {admin && (
            <Card title="Movimenti">
              <Table compact minWidth={480}>
                <thead>
                  <tr>
                    <Th>Data</Th>
                    <Th>Tipo</Th>
                    <Th num>Importo</Th>
                    <Th>Note</Th>
                  </tr>
                </thead>
                <tbody>
                  {movimentiOrdinati.length === 0 && (
                    <tr><Td colSpan={4} muted style={{ fontStyle: 'italic' }}>Nessun movimento.</Td></tr>
                  )}
                  {movimentiOrdinati.map(m => (
                    <tr key={m.id}>
                      <Td>{fmtD(m.data)}</Td>
                      <Td style={{ color: tipoColore(m.tipo), fontWeight: 600 }}>{tipoLabel(m.tipo)}</Td>
                      <Td num>{formatEuro(m.importo)}</Td>
                      <Td style={{ color: colors.textMuted }}>{m.note || '—'}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Card>
          )}

          {/* Uscite di contante pagate ai fornitori: collegate a fornitore e fatture della Tesoreria (v4.43.0).
              Solo admin: gli stessi dati si vedono anche in Cash Flow → Fornitori. */}
          {admin && (
            <Card title="Uscite di contante ai fornitori" style={{ marginTop: 24 }}>
              <p className="ui-text-muted" style={{ marginTop: 0, fontSize: 'var(--fs-xs)' }}>
                Le rettifiche negative sono uscite di contante: collegandole a un fornitore e alle sue fatture,
                le fatture risultano pagate nello Scadenzario e nell'estratto conto del Cash Flow.
              </p>
              <UsciteContanti puoModificare anno={anno} onCambio={carica} />
            </Card>
          )}
        </>
      )}
    </div>
  )
}
