// "Import e saldi" del Cash Flow (v4.58.0): riga di stato degli import in cima (dalle Attività ricorrenti) e quattro
// sezioni per fonte del dato — Banca (estratti XML CBI), Carte (estratti PDF + saldi), Fatture (ZIP AdE + PDF esteri),
// Passcom (scadenzario fornitori). Sezione da `?sez=` (link delle Attività) o dall'ultima usata (localStorage).
// Gli storici mostrano gli ultimi caricamenti con «Mostra tutti» (`useRidotto`).
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import api from '../../api/client.js'
import { colors } from '../../styles/tokens.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import {
  Badge, Button, Card, DropZone, Field, Input, KpiTile, Loading, Messaggio, Modal, SegmentedControl, Select, StatoVuoto,
  Table, Td, Th, useAvvisi, useConferma,
} from '../../components/ui'
import { scarica } from '../usaliContabile/helpers.jsx'
import { BadgeCategoria, ETICHETTE_TIPO_CONTO, Importo, oggiISO, useRidotto } from './helpers.jsx'
import ImportCarte from './ImportCarte.jsx'
import ImportFatture from './ImportFatture.jsx'
import ImportPdfEsteri from './ImportPdfEsteri.jsx'

const TIMEOUT_IMPORT = 120000
const LS_SEZIONE = 'tesoreria_import_sez'
const SEZIONI = [
  { value: 'banca', label: 'Banca' },
  { value: 'carte', label: 'Carte' },
  { value: 'fatture', label: 'Fatture' },
  { value: 'passcom', label: 'Passcom' },
]
const sezioneValida = s => SEZIONI.some(x => x.value === s)
const STATI = {
  in_ritardo: { tono: 'err', testo: 'in ritardo' },
  da_fare: { tono: 'warn', testo: 'da fare' },
  fatta: { tono: 'ok', testo: 'fatto' },
}

function ModaleAnteprima({ file, onChiudi, onImportato }) {
  const [anteprima, setAnteprima] = useState(null)
  const [errore, setErrore] = useState(null)
  const [note, setNote] = useState('')
  const [lavoro, setLavoro] = useState(true)
  const avvisi = useAvvisi()

  useEffect(() => {
    const fd = new FormData()
    fd.append('file', file)
    api.post('/tesoreria/import/anteprima', fd, { timeout: TIMEOUT_IMPORT })
      .then(r => setAnteprima(r.data))
      .catch(e => setErrore(mostraErrore(e, 'Errore nella lettura del file')))
      .finally(() => setLavoro(false))
  }, [file])

  async function conferma() {
    setLavoro(true); setErrore(null)
    try {
      const r = await api.post('/tesoreria/import/conferma', { token: anteprima.token, note: note || null },
        { timeout: TIMEOUT_IMPORT })
      avvisi.successo(`Import completato: ${r.data.n_nuovi} movimenti nuovi, ${r.data.n_saldi} saldi`
        + (r.data.previsione_salvata ? '. Salvata anche la previsione del mese' : ''))
      onImportato()
    } catch (e) {
      setErrore(mostraErrore(e, "Errore durante l'import"))
      setLavoro(false)
    }
  }

  const a = anteprima
  const footer = (
    <>
      <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
      <Button onClick={conferma} disabled={!a || a.gia_importato || lavoro}>
        {lavoro && a ? 'Import in corso…' : 'Conferma import'}
      </Button>
    </>
  )

  return (
    <Modal titolo={`Importa estratto conto — ${file.name}`} onChiudi={onChiudi} footer={footer} larghezza={760}
      chiudiSuSfondo={false}>
      <Messaggio>{errore}</Messaggio>
      {!a ? (lavoro && <Loading testo="Lettura del file…" />) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {a.gia_importato && (
            <Messaggio tipo="warn">Questo file è già stato importato il {formatData(a.gia_importato.data?.slice(0, 10))}:
              nessuna modifica possibile.</Messaggio>
          )}
          {a.discrepanze.length > 0 && (
            <Messaggio tipo="err">
              Dopo l'import i saldi non tornerebbero con i movimenti in {a.discrepanze.length} punti
              (primo: dal {formatData(a.discrepanze[0].data_da)} al {formatData(a.discrepanze[0].data_a)},
              differenza {formatEuro(a.discrepanze[0].differenza)}): probabilmente manca un estratto conto
              di un periodo intermedio. Si può importare comunque e caricare poi il periodo mancante.
            </Messaggio>
          )}
          {a.avvisi.map((t, i) => <Messaggio key={i} tipo="warn">{t}</Messaggio>)}

          <div className="ui-kpi-row">
            <KpiTile label="Conto" value={a.conto.nome} sub={`${formatData(a.data_da)} – ${formatData(a.data_a)}`} />
            <KpiTile label="Movimenti nel file" value={formatN(a.n_movimenti)} />
            <KpiTile label="Nuovi" value={formatN(a.n_nuovi)} sub={formatEuro(a.importo_nuovi)} />
            <KpiTile label="Già presenti" value={formatN(a.n_gia_presenti)} />
            <KpiTile label="Saldo finale" value={formatEuro(a.saldo_finale)} />
          </div>

          {a.per_categoria.length > 0 && (
            <Table compact maxHeight="35vh">
              <thead><tr><Th>Classificazione dei nuovi movimenti</Th><Th num>N.</Th><Th num>Importo</Th></tr></thead>
              <tbody>
                {a.per_categoria.map(c => (
                  <tr key={c.categoria_id ?? 'x'} className={c.codice === 'da_classificare' ? 'ui-riga-avviso' : undefined}>
                    <Td><BadgeCategoria nome={c.nome} colore={c.colore} /></Td>
                    <Td num>{c.n}</Td>
                    <Td num><Importo v={c.importo} /></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}

          {a.saldi_cambiati.length > 0 && (
            <Messaggio tipo="info">
              {a.saldi_cambiati.length} saldi già presenti cambieranno con quelli dell'estratto conto
              {a.saldi_cambiati.some(s => s.origine === 'manuale') && ' (compresi saldi inseriti a mano: vale la banca)'}.
            </Messaggio>
          )}
          <Field label="Note (facoltative)"><Input value={note} onChange={e => setNote(e.target.value)} /></Field>
        </div>
      )}
    </Modal>
  )
}

function ModaleScadenzario({ file, onChiudi, onImportato }) {
  const [anteprima, setAnteprima] = useState(null)
  const [data, setData] = useState(null)        // null = data di stampa del file
  const [errore, setErrore] = useState(null)
  const [note, setNote] = useState('')
  const [lavoro, setLavoro] = useState(true)
  const avvisi = useAvvisi()
  const conferma = useConferma()

  // L'anteprima dipende dalla data della fotografia (confronto con la precedente): si rifà se cambia
  useEffect(() => {
    let annullato = false
    const fd = new FormData()
    fd.append('file', file)
    if (data) fd.append('data_fotografia', data)
    setLavoro(true); setErrore(null)
    api.post('/tesoreria/scadenzario/anteprima', fd, { timeout: TIMEOUT_IMPORT })
      .then(r => { if (!annullato) setAnteprima(r.data) })
      .catch(e => { if (!annullato) setErrore(mostraErrore(e, 'Errore nella lettura del file')) })
      .finally(() => { if (!annullato) setLavoro(false) })
    return () => { annullato = true }
  }, [file, data])

  async function salva() {
    const a = anteprima
    let sostituisci = false
    if (a.sostituisce.length) {
      sostituisci = await conferma({
        titolo: 'Sostituire lo scadenzario dello stesso giorno?',
        messaggio: `Esiste già uno scadenzario del ${formatData(a.data_fotografia)} per l'anno contabile ` +
          `${a.anno_contabile} («${a.sostituisce[0].nome_file}»): viene sostituito da questo file.`,
        confermaLabel: 'Sostituisci',
      })
      if (!sostituisci) return
    }
    setLavoro(true); setErrore(null)
    try {
      const r = await api.post('/tesoreria/scadenzario/conferma',
        { token: a.token, data_fotografia: a.data_fotografia, sostituisci, note: note || null }, { timeout: TIMEOUT_IMPORT })
      const ab = r.data.abbinamenti
      avvisi.successo(`Scadenzario importato: ${r.data.n_righe} scadenze. Pagate in banca: ` +
        `${ab.n_scadenze_automatiche}, da confermare: ${ab.n_proposti}`)
      onImportato()
    } catch (e) {
      setErrore(mostraErrore(e, "Errore durante l'import"))
      setLavoro(false)
    }
  }

  const a = anteprima
  const r = a?.riepilogo
  const c = a?.confronto
  return (
    <Modal titolo={`Importa scadenzario Passcom — ${file.name}`} onChiudi={onChiudi} larghezza={820} chiudiSuSfondo={false}
      footer={<>
        <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
        <Button onClick={salva} disabled={!a || a.gia_importato || lavoro}>Conferma import</Button>
      </>}>
      <Messaggio>{errore}</Messaggio>
      {!a ? (lavoro && <Loading testo="Lettura del file…" />) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {a.gia_importato && (
            <Messaggio tipo="warn">Questo file è già stato importato (scadenzario del {formatData(a.gia_importato.data_fotografia)}).</Messaggio>
          )}
          {a.sostituisce.length > 0 && (
            <Messaggio tipo="warn">C'è già uno scadenzario del {formatData(a.data_fotografia)}: confermando verrà sostituito.</Messaggio>
          )}
          {a.avvisi.map((t, i) => <Messaggio key={i} tipo="warn">{t}</Messaggio>)}
          <Field label="Data della fotografia (di default la data di stampa)">
            <Input type="date" value={data ?? a.data_fotografia} onChange={e => e.target.value && setData(e.target.value)} />
          </Field>
          <div className="ui-kpi-row">
            <KpiTile label="Scadenze" value={formatN(r.n_scadenze)} sub={`${formatData(a.scadenza_da)} – ${formatData(a.scadenza_a)}`} />
            <KpiTile label="Totale del file" value={formatEuro(r.totale)} sub={`anno contabile ${a.anno_contabile}`} />
            <KpiTile label="Aperto netto" value={formatEuro(r.aperto)} sub={`${r.n_fornitori} fornitori, ${r.n_fornitori_saldati} compensati`} />
            <KpiTile label="Residui anni precedenti" value={formatEuro(r.residui)} sub={`${r.n_residui} scadenze`} />
          </div>
          {c ? (
            <Messaggio tipo="info">
              Rispetto allo scadenzario del {formatData(c.data_fotografia)}: {c.n_nuove} scadenze nuove
              ({formatEuro(c.importo_nuove)}), {c.n_chiuse} chiuse in contabilità ({formatEuro(c.importo_chiuse)}).
            </Messaggio>
          ) : <p className="ui-text-muted">Primo scadenzario di questo anno contabile: nessun confronto.</p>}
          <Table compact maxHeight="30vh">
            <thead><tr><Th>Fornitore</Th><Th num>Scadenze</Th><Th num>Fatture</Th><Th num>Pareggi</Th><Th num tot>Aperto</Th></tr></thead>
            <tbody>
              {r.fornitori.slice(0, 15).map(f => (
                <tr key={f.codice_fornitore}>
                  <Td>{f.fornitore}</Td><Td num>{f.n}</Td><Td num>{formatEuro(f.fatture)}</Td>
                  <Td num>{f.pareggi ? formatEuro(f.pareggi) : '—'}</Td><Td num tot>{formatEuro(f.aperto)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Field label="Note (facoltative)"><Input value={note} onChange={e => setNote(e.target.value)} /></Field>
        </div>
      )}
    </Modal>
  )
}

function ImportScadenzario({ permessi, onCambio }) {
  const [storico, setStorico] = useState(null)
  const [file, setFile] = useState(null)
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const ridotto = useRidotto(storico)

  const carica = useCallback(async () => {
    try { setStorico((await api.get('/tesoreria/scadenzario/import')).data) } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  async function elimina(i) {
    if (!(await conferma({
      titolo: `Eliminare lo scadenzario del ${formatData(i.data_fotografia)}?`,
      messaggio: 'Spariscono le sue scadenze; gli abbinamenti con la banca vengono ricalcolati sullo scadenzario ' +
        'precedente. Le conferme e i "pagati a mano" restano.',
      pericolo: true,
    }))) return
    try {
      await api.delete(`/tesoreria/scadenzario/import/${i.id}`, { params: { conferma: true } })
      carica(); onCambio()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  return (
    <Card title="Scadenzario fornitori (Passcom)">
      {permessi.puo_importare && (
        <div style={{ marginBottom: 12 }}>
          <DropZone accept=".xml" icona="📋" onFile={setFile}
            titolo="Trascina qui lo scadenzario fornitori o clicca per sceglierlo"
            sottotitolo="Da Passcom: Scadenzario fornitori, rate da pagare, esportazione Excel (file .xml)." />
        </div>
      )}
      {!storico ? <Loading /> : storico.length === 0 ? <StatoVuoto>Nessuno scadenzario caricato.</StatoVuoto> : (
        <Table compact>
          <thead><tr><Th>Fotografia del</Th><Th>Anno cont.</Th><Th>File</Th><Th num>Scadenze</Th><Th num>Totale</Th><Th>Caricato</Th><Th></Th></tr></thead>
          <tbody>
            {ridotto.visibili.map(i => (
              <tr key={i.id}>
                <Td>{formatData(i.data_fotografia)}</Td><Td>{i.anno_contabile ?? '—'}</Td>
                <Td>{i.nome_file}{i.note ? <span className="ui-text-muted"> — {i.note}</span> : null}</Td>
                <Td num>{formatN(i.n_righe)}</Td><Td num>{formatEuro(i.totale)}</Td>
                <Td muted>{formatData(i.created_at?.slice(0, 10))} {i.utente || ''}</Td>
                <Td style={{ whiteSpace: 'nowrap' }}>
                  {i.ha_file && (
                    <Button size="sm" variant="ghost"
                      onClick={() => scarica(`/tesoreria/scadenzario/import/${i.id}/file`, {}, i.nome_file).catch(e => avvisi.errore(mostraErrore(e)))}>
                      Scarica
                    </Button>
                  )}
                  {permessi.puo_importare && <Button size="sm" variant="danger-soft" onClick={() => elimina(i)}>Elimina</Button>}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {ridotto.piede}
      {file && <ModaleScadenzario file={file} onChiudi={() => setFile(null)}
        onImportato={() => { setFile(null); carica(); onCambio() }} />}
    </Card>
  )
}

function SaldiManuali({ conti, puoModificare, onCambio }) {
  const manuali = conti.filter(c => !c.ha_import && c.attivo)
  const [saldi, setSaldi] = useState(null)
  const [nuovo, setNuovo] = useState({ conto_id: '', data: oggiISO(), saldo: '', note: '' })
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const ridotto = useRidotto(saldi, 8)

  const carica = useCallback(async () => {
    try {
      setSaldi((await api.get('/tesoreria/saldi', { params: { solo_carte: true, limite: 100 } })).data)
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  const contoScelto = manuali.find(c => String(c.id) === String(nuovo.conto_id))

  async function salva() {
    try {
      await api.post('/tesoreria/saldi', { ...nuovo, conto_id: Number(nuovo.conto_id), saldo: nuovo.saldo.replace(',', '.') })
      avvisi.successo('Saldo salvato')
      setNuovo({ ...nuovo, saldo: '', note: '' })
      carica(); onCambio()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  async function elimina(s) {
    if (!(await conferma({ titolo: 'Eliminare questo saldo?', pericolo: true }))) return
    try {
      await api.delete(`/tesoreria/saldi/${s.id}`)
      carica(); onCambio()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  return (
    <Card title="Saldi delle carte e prepagate">
      <p className="ui-text-muted" style={{ marginBottom: 8 }}>
        Carte di credito: il saldo arriva dall'estratto conto PDF importato qui sopra (totale dovuto alla data di
        chiusura; non si modifica a mano). Inserirlo a mano solo se il PDF non c'è. Quando la banca lo addebita la carta
        torna a zero da sola: non serve inserire zeri. Prepagate: la disponibilità, quando si vuole.
      </p>
      {puoModificare && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', marginBottom: 12, flexWrap: 'wrap' }}>
          <Field label="Conto">
            <Select value={nuovo.conto_id} onChange={e => setNuovo({ ...nuovo, conto_id: e.target.value })}>
              <option value="">— scegli —</option>
              {manuali.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
            </Select>
          </Field>
          <Field label={contoScelto?.tipo === 'carta_credito' ? "Data di chiusura dell'estratto" : 'Al giorno'}>
            <Input type="date" value={nuovo.data} onChange={e => setNuovo({ ...nuovo, data: e.target.value })} />
          </Field>
          <Field label={contoScelto?.tipo === 'carta_credito' ? "Totale dell'estratto (€)" : 'Saldo (€)'}>
            <Input value={nuovo.saldo} inputMode="decimal" style={{ width: 140 }}
              onChange={e => setNuovo({ ...nuovo, saldo: e.target.value })} />
          </Field>
          <Field label="Note"><Input value={nuovo.note} onChange={e => setNuovo({ ...nuovo, note: e.target.value })} /></Field>
          <Button onClick={salva} disabled={!nuovo.conto_id || !nuovo.data || nuovo.saldo === ''}>Salva saldo</Button>
        </div>
      )}
      {!saldi ? <Loading /> : saldi.length === 0 ? <StatoVuoto>Nessun saldo.</StatoVuoto> : (
        <Table compact>
          <thead><tr><Th>Conto</Th><Th>Tipo</Th><Th>Data</Th><Th num>Saldo</Th><Th>Origine</Th><Th>Note</Th><Th></Th></tr></thead>
          <tbody>
            {ridotto.visibili.map(s => {
              const c = conti.find(x => x.id === s.conto_id)
              return (
                <tr key={s.id}>
                  <Td>{c?.nome}</Td>
                  <Td muted>{ETICHETTE_TIPO_CONTO[c?.tipo] || '—'}</Td>
                  <Td>{formatData(s.data)}</Td>
                  <Td num>{formatEuro(s.saldo)}</Td>
                  <Td>{s.origine === 'manuale' ? <Badge>a mano</Badge> : <Badge tono="info">estratto conto</Badge>}</Td>
                  <Td muted>{s.note || ''}</Td>
                  <Td>{puoModificare && s.origine === 'manuale' && <Button size="sm" variant="danger-soft" onClick={() => elimina(s)}>Elimina</Button>}</Td>
                </tr>
              )
            })}
          </tbody>
        </Table>
      )}
      {ridotto.piede}
    </Card>
  )
}

/** Riga di stato: per ogni import ricorrente lo stato dell'attività e l'ultimo dato; clic = apre la sua sezione. */
function RigaStato({ versione, onApri }) {
  const [voci, setVoci] = useState(null)
  useEffect(() => {
    api.get('/tesoreria/import-stato').then(r => setVoci(r.data))
      .catch(() => setVoci([]))      // riquadro di supporto: senza, la pagina resta usabile
  }, [versione])
  if (!voci?.length) return null
  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
      {voci.map(v => {
        const st = STATI[v.stato] || STATI.da_fare
        return (
          <button key={v.codice} type="button" className="ui-card" onClick={() => onApri(v.sezione)}
            title={`${v.stato === 'fatta' ? 'Fatto' : `Scadenza ${formatData(v.scadenza)}`} — apri la sezione ${SEZIONI.find(s => s.value === v.sezione)?.label}`}
            style={{ padding: '6px 10px', cursor: 'pointer', textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 2, minWidth: 140 }}>
            <span style={{ display: 'flex', gap: 6, alignItems: 'center', fontWeight: 600 }}>
              {v.titolo} <Badge tono={st.tono}>{st.testo}</Badge>
            </span>
            <span className="ui-text-muted" style={{ fontSize: 'var(--fs-xs)' }}>
              {v.ultimo ? `${v.ultimo_testo} ${formatData(v.ultimo)}` : 'mai caricato'}
              {v.stato !== 'fatta' && ` · entro il ${formatData(v.scadenza)}`}
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default function TabImport({ conti, permessi, onCambio }) {
  const [storico, setStorico] = useState(null)
  const [file, setFile] = useState(null)
  const [params, setParams] = useSearchParams()
  const [sezione, setSezione] = useState(() => {
    const daUrl = new URLSearchParams(window.location.search).get('sez')
    if (sezioneValida(daUrl)) return daUrl
    try {
      const salvata = localStorage.getItem(LS_SEZIONE)
      return sezioneValida(salvata) ? salvata : 'banca'
    } catch { return 'banca' }     // preferenza non leggibile: prima sezione
  })
  const [versione, setVersione] = useState(0)
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const ridotto = useRidotto(storico)

  const cambiaSezione = s => {
    setSezione(s)
    try { localStorage.setItem(LS_SEZIONE, s) } catch { /* preferenza non salvata */ }
  }
  // `?sez=` dai link delle Attività: apre la sezione anche a pagina già aperta, poi si toglie dall'indirizzo
  const richiesta = params.get('sez')
  useEffect(() => {
    if (!richiesta) return
    if (sezioneValida(richiesta)) cambiaSezione(richiesta)
    setParams(p => { p.delete('sez'); return p }, { replace: true })
  }, [richiesta]) // eslint-disable-line react-hooks/exhaustive-deps -- solo quando cambia il parametro
  const cambiato = () => { setVersione(v => v + 1); onCambio() }

  const carica = useCallback(async () => {
    try { setStorico((await api.get('/tesoreria/import')).data) } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  async function rileggi() {
    if (!(await conferma({
      titolo: 'Rileggere i file originali?',
      messaggio: 'Controparte e descrizione di tutti i movimenti vengono ricalcolate dai file XML già ' +
        'caricati, poi si riapplicano le regole. Le categorie corrette a mano non cambiano.',
    }))) return
    try {
      const r = (await api.post('/tesoreria/import/riprocessa', null, { timeout: TIMEOUT_IMPORT })).data
      avvisi.successo(`Riletti ${r.n_riletti} movimenti: ${r.n_aggiornati} aggiornati, ` +
        `${r.ricalcolo.n_cambiati} con categoria cambiata`)
      cambiato()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  async function elimina(i) {
    if (!(await conferma({
      titolo: `Eliminare l'import di «${i.nome_file}»?`,
      messaggio: `Spariscono i ${i.n_collegati} movimenti che questo file ha inserito per primo (anche se un ` +
        'file caricato dopo li conteneva) e i saldi che ha scritto. Per riaverli va ricaricato il file.',
      pericolo: true,
    }))) return
    try {
      const r = await api.delete(`/tesoreria/import/${i.id}`, { params: { conferma: true } })
      avvisi.successo(`Import eliminato: ${r.data.movimenti_eliminati} movimenti, ${r.data.saldi_eliminati} saldi`)
      carica(); cambiato()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <RigaStato versione={versione} onApri={cambiaSezione} />
      <SegmentedControl options={SEZIONI} value={sezione} onChange={cambiaSezione} />

      {sezione === 'banca' && <>
        {permessi.puo_importare && (
          <Card title="Importa estratto conto">
            <DropZone accept=".xml" icona="🏦" onFile={setFile}
              titolo="Trascina qui l'estratto conto XML (formato CBI) o clicca per sceglierlo"
              sottotitolo="Il conto si riconosce dall'IBAN. I movimenti già caricati vengono saltati: si possono ricaricare periodi sovrapposti." />
          </Card>
        )}

        <Card title="Import caricati" actions={permessi.puo_importare && storico?.length > 0 && (
          <Button size="sm" variant="secondary" onClick={rileggi}>Rileggi i file originali</Button>
        )}>
          {!storico ? <Loading /> : storico.length === 0 ? <StatoVuoto>Nessun import.</StatoVuoto> : (
            <Table compact>
              <thead>
                <tr>
                  <Th>Caricato</Th><Th>Conto</Th><Th>File</Th><Th>Periodo</Th>
                  <Th num>Nuovi</Th><Th num>Già presenti</Th><Th>Utente</Th><Th></Th>
                </tr>
              </thead>
              <tbody>
                {ridotto.visibili.map(i => (
                  <tr key={i.id}>
                    <Td style={{ whiteSpace: 'nowrap' }}>{formatData(i.created_at?.slice(0, 10))}</Td>
                    <Td>{i.conto_nome}</Td>
                    <Td>
                      {i.nome_file}
                      {i.avvisi.length > 0 && <> <Badge tono="warn" title={i.avvisi.join('\n')}>avvisi</Badge></>}
                    </Td>
                    <Td style={{ whiteSpace: 'nowrap' }}>{formatData(i.data_da)} – {formatData(i.data_a)}</Td>
                    <Td num>{i.n_nuovi}</Td>
                    <Td num style={{ color: colors.textMuted }}>{i.n_gia_presenti}</Td>
                    <Td muted>{i.utente || '—'}</Td>
                    <Td style={{ whiteSpace: 'nowrap' }}>
                      {i.ha_file && (
                        <Button size="sm" variant="ghost"
                          onClick={() => scarica(`/tesoreria/import/${i.id}/file`, {}, i.nome_file).catch(e => avvisi.errore(mostraErrore(e)))}>
                          Scarica
                        </Button>
                      )}
                      {permessi.puo_importare && <Button size="sm" variant="danger-soft" onClick={() => elimina(i)}>Elimina</Button>}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
          {ridotto.piede}
        </Card>
      </>}

      {sezione === 'carte' && <>
        <ImportCarte permessi={permessi} onCambio={cambiato} />
        <SaldiManuali conti={conti} puoModificare={permessi.puo_modificare} onCambio={cambiato} />
      </>}

      {sezione === 'fatture' && <>
        <ImportFatture permessi={permessi} onCambio={cambiato} />
        <ImportPdfEsteri permessi={permessi} onCambio={cambiato} />
      </>}

      {sezione === 'passcom' && <ImportScadenzario permessi={permessi} onCambio={cambiato} />}

      {file && (
        <ModaleAnteprima file={file} onChiudi={() => setFile(null)}
          onImportato={() => { setFile(null); carica(); cambiato() }} />
      )}
    </div>
  )
}
