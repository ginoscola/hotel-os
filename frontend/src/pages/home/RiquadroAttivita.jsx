// Riquadro in cima alla Home (solo admin): attività ricorrenti in ritardo o in scadenza nei prossimi 7 giorni e
// documenti fiscali caricati in Tesoreria ancora da confermare o da verificare (v4.42.0).
// Se una chiamata fallisce la sua riga non compare: il cruscotto resta usabile.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../../api/client.js'
import { Messaggio } from '../../components/ui'

export default function RiquadroAttivita() {
  const [r, setR] = useState(null)
  const [doc, setDoc] = useState(null)
  useEffect(() => {
    // Endpoint solo admin: per gli altri utenti l'errore (403) è previsto e il riquadro resta nascosto
    api.get('/attivita/riepilogo').then(x => setR(x.data)).catch(() => setR(null))
    // Serve il permesso di vedere la Tesoreria: senza (403) l'avviso semplicemente non compare
    api.get('/tesoreria/documenti-fiscali/riepilogo').then(x => setDoc(x.data)).catch(() => setDoc(null))
  }, [])

  const parti = []
  if (r?.in_ritardo) parti.push(`${r.in_ritardo} attività in ritardo`)
  if (r?.da_fare_7gg) parti.push(`${r.da_fare_7gg} da fare entro 7 giorni`)
  const partiDoc = []
  if (doc?.da_verificare) partiDoc.push(`${doc.da_verificare} da verificare`)
  if (doc?.da_confermare) partiDoc.push(`${doc.da_confermare} da confermare`)
  if (!parti.length && !partiDoc.length) return null

  return (
    <div style={{ marginBottom: 16, display: 'flex', flexDirection: 'column', gap: 8 }}>
      {parti.length > 0 && (
        <Messaggio tipo={r.in_ritardo ? 'warn' : 'info'}>
          Attività ricorrenti: {parti.join(' · ')} — <Link to="/attivita">apri lo scadenziario</Link>
        </Messaggio>
      )}
      {partiDoc.length > 0 && (
        <Messaggio tipo={doc.da_verificare ? 'warn' : 'info'}>
          Documenti fiscali caricati: {partiDoc.join(' · ')} — <Link to="/tesoreria?tab=documenti">apri Tesoreria → Documenti fiscali</Link>
        </Messaggio>
      )}
    </div>
  )
}
