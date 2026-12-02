// Documenti fiscali (v4.41.0): si caricano i PDF (dichiarazioni IVA, Redditi SC, IRAP dal cassetto fiscale, avvisi
// TARI), HotelOS li legge e propone cosa inserire nei Dati fiscali; con «Conferma» i dati vengono inseriti, il calendario
// fiscale ricalcolato, l'attività dello scadenziario spuntata e il PDF archiviato con un nome leggibile.
// I documenti non riconosciuti o letti senza certezza restano "da verificare": li elabora Claude (skill /documenti-fiscali).
// Quietanze F24 e modelli F23 (v4.42.0): solo archivio, con l'elenco dei tributi consultabile.
import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { formatData, formatEuro, leggiErroreBlob, mostraErrore } from '../../utils/format.js'
import { Badge, Button, Card, DropZone, Loading, Messaggio, StatoVuoto, Table, Td, Th, useAvvisi, useConferma } from '../../components/ui'
import { scarica } from '../usaliContabile/helpers.jsx'

function Righe({ righe }) {
  if (!righe?.length) return null
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      {righe.map((r, i) => (
        <div key={i} style={{ fontSize: 13 }}>
          {r.campo}: <span className="ui-text-muted">{r.prima}</span> → <b>{r.dopo}</b>
        </div>
      ))}
    </div>
  )
}

// Righe di una quietanza F24 o di un F23, apribili sotto la descrizione
function Tributi({ tributi }) {
  if (!tributi?.length) return null
  return (
    <details style={{ marginTop: 4 }}>
      <summary style={{ cursor: 'pointer', fontSize: 12 }}>{tributi.length === 1 ? '1 tributo' : `${tributi.length} tributi`}</summary>
      <Table compact>
        <thead><tr><Th>Sezione</Th><Th>Codice e riferimento</Th><Th num>A debito</Th><Th num>A credito</Th></tr></thead>
        <tbody>
          {tributi.map((t, i) => (
            <tr key={i}>
              <Td>{t.sezione}</Td><Td>{t.estremi}</Td>
              <Td num>{Number(t.debito) ? formatEuro(Number(t.debito)) : ''}</Td>
              <Td num>{Number(t.credito) ? formatEuro(Number(t.credito)) : ''}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </details>
  )
}

export function AvvisoDaVerificare({ n }) {
  if (!n) return null
  return (
    <Messaggio tipo="warn">
      <b>{n === 1 ? '1 documento non riconosciuto o letto senza certezza' : `${n} documenti non riconosciuti o letti senza certezza`}</b>:
      non viene inserito niente in automatico. Per farli elaborare: apri Claude Code sul server (cartella{' '}
      <code>/srv/progetti/hotel-os</code>) e scrivi <code>/documenti-fiscali</code>. Claude legge i PDF, ti mostra i
      valori trovati e, dopo il tuo ok, li porta qui tra i «Da confermare»: la conferma finale resta tua. Se un documento
      non serve, «Archivia senza dati» o «Togli».
    </Messaggio>
  )
}

export default function TabDocumentiFiscali({ permessi }) {
  const [dati, setDati] = useState(null)
  const [errore, setErrore] = useState(null)
  const [occupato, setOccupato] = useState(false)
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const puo = permessi?.puo_importare

  const carica = useCallback(async () => {
    try { setDati((await api.get('/tesoreria/documenti-fiscali')).data); setErrore(null) } catch (e) { setErrore(mostraErrore(e)) }
  }, [])
  useEffect(() => { carica() }, [carica])

  async function caricaFile(file) {
    const fd = new FormData()
    fd.append('files', file)
    try {
      const r = (await api.post('/tesoreria/documenti-fiscali', fd)).data
      for (const d of r.doppioni) avvisi.errore(`${d.nome_file}: non caricato, ${d.motivo}`)
      for (const c of r.caricati) {
        if (c.stato === 'da_verificare') avvisi.errore(`${c.nome_file}: da verificare (${c.motivo})`)
        else avvisi.successo(`${c.nome_file}: ${c.descrizione}`)
      }
    } catch (e) { avvisi.errore(mostraErrore(e)) }
    carica()
  }

  async function confermaDoc(d) {
    setOccupato(true)
    try {
      const r = (await api.post(`/tesoreria/documenti-fiscali/${d.id}/conferma`)).data
      avvisi.successo(r.inserito ? `${d.descrizione}: dati inseriti e archiviato` : `${d.descrizione}: archiviato`)
    } catch (e) { avvisi.errore(mostraErrore(e)) }
    setOccupato(false)
    carica()
  }

  async function confermaTutti() {
    if (!(await conferma({
      titolo: `Confermare ${dati.da_confermare.length} documenti?`,
      messaggio: 'Per ognuno vengono inseriti i dati indicati nella colonna «Cosa succede» e il PDF va in archivio.',
    }))) return
    for (const d of dati.da_confermare) await confermaDoc(d)
  }

  async function archiviaSenzaDati(d) {
    if (!(await conferma({
      titolo: 'Archiviare senza inserire dati?',
      messaggio: `«${d.nome_file}» va in archivio così com'è: usare quando i dati sono già stati inseriti a mano o il documento non serve.`,
    }))) return
    try { await api.post(`/tesoreria/documenti-fiscali/${d.id}/archivia`, { nota: 'Archiviato senza inserire dati.' }) } catch (e) { avvisi.errore(mostraErrore(e)) }
    carica()
  }

  async function togli(d) {
    if (!(await conferma({ titolo: `Togliere «${d.nome_file}»?`, messaggio: 'Il file viene cancellato, nessun dato è stato inserito.', pericolo: true }))) return
    try { await api.delete(`/tesoreria/documenti-fiscali/${d.id}`) } catch (e) { avvisi.errore(mostraErrore(e)) }
    carica()
  }

  const pdf = d => scarica(`/tesoreria/documenti-fiscali/${d.id}/file`, {}, d.percorso.split('/').pop())
    .catch(async e => avvisi.errore(mostraErrore(await leggiErroreBlob(e), 'Download non riuscito')))

  if (errore) return <Messaggio>{errore}</Messaggio>
  if (!dati) return <Loading />
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <AvvisoDaVerificare n={dati.da_verificare.length} />
      {puo && (
        <DropZone multiple accept=".pdf" onFile={caricaFile} icona="📄" titolo="Trascina qui i PDF dei documenti fiscali"
          sottotitolo="Dichiarazioni IVA, Redditi SC (anche un quadro per file), IRAP, quietanze F24 e F23 dal cassetto fiscale; avvisi TARI dalla PEC. Nomi dei file come sono." />
      )}

      <Card title={`Da confermare: ${dati.da_confermare.length}`}
        actions={puo && dati.da_confermare.length > 1 && <Button size="sm" onClick={confermaTutti} disabled={occupato}>Conferma tutti</Button>}>
        {dati.da_confermare.length === 0 ? <StatoVuoto>Nessun documento in attesa.</StatoVuoto> : (
          <Table compact>
            <thead><tr><Th>Documento</Th><Th>Cosa succede confermando</Th><Th /></tr></thead>
            <tbody>
              {dati.da_confermare.map(d => (
                <tr key={d.id}>
                  <Td>
                    <div>{d.descrizione}</div>
                    <div className="ui-text-muted" style={{ fontSize: 12 }}>{d.nome_file}</div>
                    {d.motivo && <Badge tono="warn">{d.motivo}</Badge>}
                    <Tributi tributi={d.tributi} />
                  </Td>
                  <Td>
                    <Righe righe={d.proposta.righe} />
                    <div className="ui-text-muted" style={{ fontSize: 12 }}>{d.proposta.nota}</div>
                  </Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>
                    <Button size="sm" variant="ghost" onClick={() => pdf(d)}>PDF</Button>
                    {puo && <>
                      {' '}<Button size="sm" onClick={() => confermaDoc(d)} disabled={occupato}>{d.proposta.inserisce ? 'Conferma' : 'Archivia'}</Button>
                      {' '}<Button size="sm" variant="ghost" onClick={() => togli(d)}>Togli</Button>
                    </>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>

      {dati.da_verificare.length > 0 && (
        <Card title={`Da verificare: ${dati.da_verificare.length}`}>
          <Table compact>
            <thead><tr><Th>File</Th><Th>Perché</Th><Th /></tr></thead>
            <tbody>
              {dati.da_verificare.map(d => (
                <tr key={d.id} className="ui-riga-avviso">
                  <Td><div>{d.nome_file}</div><div className="ui-text-muted" style={{ fontSize: 12 }}>{d.descrizione}</div></Td>
                  <Td>{d.motivo}</Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>
                    <Button size="sm" variant="ghost" onClick={() => pdf(d)}>PDF</Button>
                    {puo && <>
                      {' '}<Button size="sm" variant="secondary" onClick={() => archiviaSenzaDati(d)}>Archivia senza dati</Button>
                      {' '}<Button size="sm" variant="ghost" onClick={() => togli(d)}>Togli</Button>
                    </>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      <Card title={`Archivio: ${dati.archivio.length}`}>
        {dati.archivio.length === 0 ? <StatoVuoto>Nessun documento archiviato.</StatoVuoto> : (
          <Table compact>
            <thead><tr><Th>Archiviato</Th><Th>Documento</Th><Th>Dati inseriti</Th><Th /></tr></thead>
            <tbody>
              {dati.archivio.map(d => (
                <tr key={d.id}>
                    <Td style={{ whiteSpace: 'nowrap' }}>{formatData(d.archiviato_il?.slice(0, 10))}</Td>
                    <Td>
                      <div>{d.descrizione}</div>
                      <div className="ui-text-muted" style={{ fontSize: 12 }}>{d.percorso.split('/').pop()}</div>
                      <Tributi tributi={d.tributi} />
                    </Td>
                    <Td>
                      {d.esito?.inserito ? <Righe righe={d.esito.righe} /> : <span className="ui-text-muted">{d.esito?.nota}</span>}
                      {d.esito?.attivita?.length > 0 && <div className="ui-text-muted" style={{ fontSize: 12 }}>Attività spuntata: {d.esito.attivita.join(', ')}</div>}
                    </Td>
                  <Td><Button size="sm" variant="ghost" onClick={() => pdf(d)}>PDF</Button></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  )
}
