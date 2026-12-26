// Helper condivisi del modulo Tesoreria: permessi, date locali, importi, elenchi di conti e
// categorie, avviso delle parti passate a HotelOS v5.
import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { getPermessiModuli } from '../../components/ProtectedRoute.jsx'
import { colors } from '../../styles/tokens.js'
import { formatEuro, isoLocale, mostraErrore, oggiIso } from '../../utils/format.js'
import { isAdmin } from '../../utils/auth.js'
import { Badge, Button, Messaggio, Select, useAvvisi } from '../../components/ui'

export const MODULO = 'tesoreria'

const URL_CASH_FLOW_V5 = 'https://hotelos5.kmdimare-hub.com/m/tesoreria'

/** Avviso delle parti del Cash Flow che dal 26/12/2026 si modificano in HotelOS v5: `cosa` (con il verbo) e pagina di HotelOS v5. */
export function AvvisoV5({ cosa, pagina, etichetta, children }) {
  return (
    <Messaggio tipo="info">
      Dal 26/12/2026 {cosa} in <strong>HotelOS v5</strong>; qui resta la consultazione. {children}{' '}
      <a href={`${URL_CASH_FLOW_V5}/${pagina}`} target="_blank" rel="noopener noreferrer">
        Apri {etichetta} in HotelOS v5
      </a>
    </Messaggio>
  )
}

/** Causale del movimento (solo la descrizione breve); testo completo della banca se non disponibile. */
export const causaleDi = m => (m.causale ?? m.descrizione) || '—'

/** Query string dei parametri non vuoti (per gli URL di export). */
export function queryString(params) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => { if (v !== '' && v != null && v !== false) q.set(k, v) })
  return q.toString()
}

/** Permessi dell'utente sul modulo (admin sempre tutto, come il backend). */
export function permessiTesoreria() {
  if (isAdmin()) return { puo_vedere: true, puo_modificare: true, puo_importare: true }
  const p = getPermessiModuli()?.[MODULO] || {}
  return { puo_vedere: !!p.puo_vedere, puo_modificare: !!p.puo_modificare, puo_importare: !!p.puo_importare }
}

// Strutture a cui può riferirsi una caparra (dalla causale dei bonifici)
export const STRUTTURE = [{ code: 'DPH', nome: 'Du Parc' }, { code: 'CLB', nome: 'Club Hotel' }, { code: 'INT', nome: 'International' }]

export const MESI_BREVI = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic']

// Data locale in formato ISO: definita una volta sola in utils/format.js, qui riesportata.
export { isoLocale }
export const oggiISO = oggiIso

// ── Anno solare (1/1–31/12) o alberghiero (1/10–30/9, identificato dall'anno di fine: 2026 = 2025/26) ──
export const LS_TIPO_ANNO = 'tesoreria_tipo_anno'
export const OPZIONI_TIPO_ANNO = [{ value: 'solare', label: 'Anno solare' }, { value: 'alberghiero', label: 'Anno alberghiero' }]

export function intervalloAnno(anno, tipo) {
  return tipo === 'alberghiero' ? [`${anno - 1}-10-01`, `${anno}-09-30`] : [`${anno}-01-01`, `${anno}-12-31`]
}
/** Anno (solare o alberghiero) del giorno; `d` è un Date. */
export function annoDi(d, tipo) {
  return tipo === 'alberghiero' && d.getMonth() >= 9 ? d.getFullYear() + 1 : d.getFullYear()
}
export function etichettaAnno(anno, tipo) {
  return tipo === 'alberghiero' ? `${anno - 1}/${String(anno).slice(2)}` : String(anno)
}
/** Periodo "da inizio anno a oggi" o "anno precedente intero", per le scorciatoie di Consuntivo e Movimenti. */
export function periodoAnno(tipo, quale) {
  const anno = annoDi(new Date(), tipo)
  if (quale === 'precedente') return intervalloAnno(anno - 1, tipo)
  return [intervalloAnno(anno, tipo)[0], oggiISO()]
}

/** Storico ridotto agli ultimi `n` elementi con «Mostra tutti (N)» / «Mostra solo gli ultimi n» (Import e saldi).
 *  Uso: `const r = useRidotto(storico)` → `r.visibili.map(…)` nella tabella e `{r.piede}` sotto. */
export function useRidotto(lista, n = 5) {
  const [tutti, setTutti] = useState(false)
  const totale = lista?.length || 0
  const visibili = !lista ? [] : tutti ? lista : lista.slice(0, n)
  const piede = totale > n ? (
    <div style={{ marginTop: 6 }}>
      <Button size="sm" variant="ghost" onClick={() => setTutti(t => !t)}>
        {tutti ? `Mostra solo gli ultimi ${n}` : `Mostra tutti (${totale})`}
      </Button>
    </div>
  ) : null
  return { visibili, piede }
}

/** Importo in euro, rosso se negativo. */
export function Importo({ v, forte }) {
  if (v == null) return <span style={{ color: colors.textSubtle }}>—</span>
  return (
    <span className="ui-num" style={{ color: v < 0 ? colors.danger : undefined, fontWeight: forte ? 600 : undefined }}>
      {formatEuro(v)}
    </span>
  )
}

export function BadgeCategoria({ nome, colore, manuale }) {
  return (
    <span style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
      <Badge colore={colore || undefined}>{nome || 'Da classificare'}</Badge>
      {manuale && <Badge tono="warn" title="Categoria assegnata a mano: le regole non la cambiano">manuale</Badge>}
    </span>
  )
}

export const ETICHETTE_TIPO_CONTO = {
  conto: 'Conto corrente', carta_credito: 'Carta di credito', prepagata: 'Prepagata', cassa: 'Cassa',
}
export const ETICHETTE_SEGNO = { entrata: 'Solo entrate', uscita: 'Solo uscite', entrambi: 'Entrate e uscite' }

/** Conti e categorie, ricaricabili. */
export function useAnagrafiche() {
  const [conti, setConti] = useState([])
  const [categorie, setCategorie] = useState([])
  const avvisi = useAvvisi()
  const carica = useCallback(async () => {
    try {
      const [c, k] = await Promise.all([api.get('/tesoreria/conti'), api.get('/tesoreria/categorie')])
      setConti(c.data)
      setCategorie(k.data)
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { carica() }, [carica])
  return { conti, categorie, ricarica: carica }
}

export function SelectCategoria({ categorie, value, onChange, vuota = '— scegli —', soloAttive = true, ...rest }) {
  return (
    <Select value={value ?? ''} onChange={e => onChange(e.target.value ? Number(e.target.value) : null)} {...rest}>
      {vuota != null && <option value="">{vuota}</option>}
      {categorie.filter(c => !soloAttive || c.attivo || c.id === value).map(c => (
        <option key={c.id} value={c.id}>{c.nome}{c.attivo ? '' : ' (disattivata)'}</option>
      ))}
    </Select>
  )
}

/** Modalità di pagamento delle fatture collegate a una spesa straordinaria (come services/tesoreria_spese_straordinarie). */
export const MODALITA_PAGAMENTO = [
  { value: 'bonifico', label: 'Bonifico' }, { value: 'riba', label: 'Ri.Ba.' }, { value: 'sdd', label: 'Addebito diretto (SDD)' },
  { value: 'assegno', label: 'Assegno' }, { value: 'carta', label: 'Carta' }, { value: 'contanti', label: 'Contanti' },
]
