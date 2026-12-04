// Pagamento in contanti di un fornitore (v4.43.0). Il pagamento è un'uscita della Cassa di Corrispettivi:
// - senza `cassaId` ("Pagata in contanti" da Tesoreria) crea l'uscita in Cassa e la collega (serve essere admin,
//   come per scrivere in Cassa);
// - con `cassaId` collega un'uscita già inserita in Cassa (data e importo sono quelli della Cassa).
// Si scelgono il fornitore (se non è già dato) e le fatture o scadenze che il pagamento chiude.
import { useEffect, useMemo, useState } from 'react'
import api from '../../api/client.js'
import { formatData, formatEuro, mostraErrore } from '../../utils/format.js'
import { Badge, Button, Field, Input, Loading, Messaggio, Modal, StatoVuoto, Table, Td, Th, useAvvisi } from '../../components/ui'
import { oggiISO } from './helpers.jsx'

const ETICHETTE_STATO = {
  aperta: 'aperta', scaduta: 'scaduta', residuo: 'residuo', da_confermare: 'da confermare', da_registrare: 'da registrare',
  chiusa: 'chiusa', pagata_banca: 'pagata in banca', pagata_manuale: 'pagata a mano', pagata_carta: 'carta',
}

/** Elenco dei fornitori (P.IVA e nome) per la scelta: caricato una volta sola. */
function useFornitori(attivo) {
  const [elenco, setElenco] = useState(null)
  useEffect(() => {
    if (!attivo) return
    api.get('/tesoreria/fornitori').then(r => setElenco(r.data.fornitori))
      .catch(() => setElenco([]))   // l'errore lo mostra il campo fornitore vuoto; il salvataggio lo segnala
  }, [attivo])
  return elenco
}

export default function ModaleContanti({ cassaId, piva: pivaIniziale, fornitore: nomeIniziale, fornitoreFisso = false,
  data: dataIniziale,
  importo: importoIniziale, chiavi: chiaviIniziali, nota: notaCassa, collegata = false, onChiudi, onFatto }) {
  const [piva, setPiva] = useState(pivaIniziale || '')
  const [testoFornitore, setTestoFornitore] = useState(nomeIniziale || '')
  const [data, setData] = useState(dataIniziale || oggiISO())
  const [importo, setImporto] = useState(importoIniziale != null ? String(importoIniziale) : '')
  const [nota, setNota] = useState('')
  const [documenti, setDocumenti] = useState(null)
  const [scelte, setScelte] = useState(() => new Set(chiaviIniziali || []))
  const [errore, setErrore] = useState(null)
  const [lavoro, setLavoro] = useState(false)
  const avvisi = useAvvisi()
  const fornitori = useFornitori(!fornitoreFisso)

  useEffect(() => {
    if (!piva || !data) { setDocumenti(null); return }
    setDocumenti(null)
    api.get('/tesoreria/contanti/documenti', { params: { piva, data, cassa_id: cassaId || undefined } })
      .then(r => {
        setDocumenti(r.data)
        if (cassaId && collegata) setScelte(new Set(r.data.filter(d => d.scelto).map(d => d.chiave)))
      })
      .catch(e => { setDocumenti([]); setErrore(mostraErrore(e)) })
  }, [piva, data, cassaId, collegata])

  const sceglieFornitore = testo => {
    setTestoFornitore(testo)
    const f = (fornitori || []).find(x => x.nome === testo)
    setPiva(f ? f.piva : '')
    setScelte(new Set())
  }
  const totaleScelte = useMemo(() => (documenti || []).filter(d => scelte.has(d.chiave)).reduce((s, d) => s + d.importo, 0),
    [documenti, scelte])
  const importoNum = parseFloat(String(importo).replace(',', '.')) || 0
  const differenza = scelte.size ? importoNum - totaleScelte : null

  async function salva() {
    setErrore(null)
    if (!piva) { setErrore('Scegli il fornitore'); return }
    if (!cassaId && importoNum <= 0) { setErrore("L'importo deve essere maggiore di zero"); return }
    setLavoro(true)
    try {
      if (cassaId) {
        await api.put(`/tesoreria/contanti/${cassaId}`, { piva, chiavi: [...scelte] })
        avvisi.successo('Uscita di cassa collegata al fornitore')
      } else {
        await api.post('/tesoreria/contanti', { data, importo: importoNum, piva, chiavi: [...scelte], nota: nota || null })
        avvisi.successo('Pagamento in contanti registrato anche in Cassa')
      }
      onFatto()
    } catch (e) { setErrore(mostraErrore(e)); setLavoro(false) }
  }

  async function scollega() {
    setLavoro(true)
    try {
      await api.delete(`/tesoreria/contanti/${cassaId}`)
      avvisi.successo('Collegamento tolto: le fatture tornano aperte')
      onFatto()
    } catch (e) { setErrore(mostraErrore(e)); setLavoro(false) }
  }

  const imposta = (chiave, on) => setScelte(s => {
    const n = new Set(s)
    if (on) n.add(chiave); else n.delete(chiave)
    return n
  })

  return (
    <Modal titolo={cassaId ? 'Uscita di cassa: fornitore e fatture' : 'Pagata in contanti'} onChiudi={onChiudi}
      larghezza={760}
      footer={<>
        {cassaId && collegata && <Button variant="danger-soft" onClick={scollega} disabled={lavoro}>Scollega</Button>}
        <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
        <Button onClick={salva} disabled={lavoro || !piva}>{cassaId ? 'Collega' : 'Registra in Cassa'}</Button>
      </>}>
      {errore && <Messaggio onChiudi={() => setErrore(null)}>{errore}</Messaggio>}
      <p className="ui-text-muted" style={{ marginTop: 0 }}>
        {cassaId
          ? `Uscita della Cassa del ${formatData(data)} di ${formatEuro(importoNum)}${notaCassa ? ` («${notaCassa}»)` : ''}: data e importo si cambiano in Corrispettivi → Cassa.`
          : "Crea l'uscita di contante in Corrispettivi → Cassa (il saldo della cassa scende) e chiude le fatture scelte."}
      </p>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: 12 }}>
        <Field label="Fornitore" style={{ flex: '1 1 260px' }}>
          {fornitoreFisso ? <Input value={nomeIniziale || pivaIniziale} disabled /> : (
            <>
              <Input list="tesoreria-fornitori-contanti" value={testoFornitore} placeholder="Cerca per nome"
                onChange={e => sceglieFornitore(e.target.value)} />
              <datalist id="tesoreria-fornitori-contanti">
                {(fornitori || []).map(f => <option key={f.piva} value={f.nome} />)}
              </datalist>
            </>
          )}
        </Field>
        {!cassaId && (
          <>
            <Field label="Data"><Input type="date" value={data} onChange={e => setData(e.target.value)} /></Field>
            <Field label="Importo pagato">
              <Input type="number" step="0.01" min="0" value={importo} className="ui-num" style={{ width: 130, textAlign: 'right' }}
                onChange={e => setImporto(e.target.value)} />
            </Field>
            <Field label="Nota in Cassa (facoltativa)" style={{ flex: '1 1 200px' }}>
              <Input value={nota} placeholder="automatica: Contanti – fornitore ft …" onChange={e => setNota(e.target.value)} />
            </Field>
          </>
        )}
      </div>
      {!piva ? <StatoVuoto>Scegli il fornitore per vedere le sue fatture.</StatoVuoto>
        : documenti === null ? <Loading />
          : documenti.length === 0 ? <StatoVuoto>Nessuna fattura o scadenza aperta in questo periodo: il pagamento resta collegato solo al fornitore.</StatoVuoto> : (
            <Table compact maxHeight="40vh">
              <thead>
                <tr><Th></Th><Th>Documento</Th><Th>Data doc.</Th><Th>Scadenza</Th><Th num>Da pagare</Th><Th>Stato</Th></tr>
              </thead>
              <tbody>
                {documenti.map(d => (
                  <tr key={d.chiave} className={d.altro_contante ? 'ui-riga-attenuata' : undefined}>
                    <Td>
                      <input type="checkbox" aria-label="Scegli" disabled={d.altro_contante} checked={scelte.has(d.chiave)}
                        onChange={e => imposta(d.chiave, e.target.checked)} />
                    </Td>
                    <Td>{d.numero || '—'} <span className="ui-text-muted">{d.origine === 'passcom' ? '(Passcom)' : '(fattura SDI)'}</span></Td>
                    <Td muted>{formatData(d.data_documento)}</Td>
                    <Td muted>{formatData(d.data_scadenza)}</Td>
                    <Td num>{formatEuro(d.importo)}</Td>
                    <Td>
                      {d.altro_contante ? <Badge tono="info">già pagata in contanti</Badge>
                        : <Badge tono={d.stato === 'scaduta' ? 'err' : 'neutral'}>{ETICHETTE_STATO[d.stato] || d.stato}</Badge>}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      {scelte.size > 0 && (
        <p style={{ marginBottom: 0 }}>
          Fatture scelte: {formatEuro(totaleScelte)}
          {Math.abs(differenza) >= 0.01 && <span className="ui-text-muted"> · differenza con il contante {formatEuro(differenza)} (resterà come nota nell'estratto conto)</span>}
        </p>
      )}
    </Modal>
  )
}
