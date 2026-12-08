// Import degli estratti conto PDF delle carte (American Express, Carta BCC, prepagata TASCA), v4.48.0: anteprima con
// controllo di quadratura e saldi inseriti a mano che l'estratto sostituisce, conferma, storico con PDF ed eliminazione.
// Prepagata: il saldo è la «Disponibilità» del PDF al giorno in cui è stato scaricato (v4.50.0).
// Le spese vanno ai fornitori (Fornitori → «Spese con carta da assegnare»); in banca resta l'addebito mensile.
import { useCallback, useEffect, useState } from 'react'
import api from '../../api/client.js'
import { colors } from '../../styles/tokens.js'
import { formatData, formatEuro, formatN, mostraErrore } from '../../utils/format.js'
import {
  Badge, Button, Card, DropZone, Field, Input, KpiTile, Loading, Messaggio, Modal, StatoVuoto, Table, Td, Th,
  useAvvisi, useConferma,
} from '../../components/ui'
import { scarica } from '../usaliContabile/helpers.jsx'
import { useRidotto } from './helpers.jsx'

const TIMEOUT_IMPORT = 120000
const TIPI = { spesa: 'Spesa', costo: 'Costo carta', ricarica: 'Ricarica' }

function ModaleAnteprimaCarta({ file, onChiudi, onImportato }) {
  const [a, setA] = useState(null)
  const [errore, setErrore] = useState(null)
  const [note, setNote] = useState('')
  const [lavoro, setLavoro] = useState(true)
  const avvisi = useAvvisi()

  useEffect(() => {
    const fd = new FormData()
    fd.append('file', file)
    api.post('/tesoreria/carte/import/anteprima', fd, { timeout: TIMEOUT_IMPORT })
      .then(r => setA(r.data))
      .catch(e => setErrore(mostraErrore(e, 'Errore nella lettura del file')))
      .finally(() => setLavoro(false))
  }, [file])

  async function conferma() {
    setLavoro(true); setErrore(null)
    try {
      const r = (await api.post('/tesoreria/carte/import/conferma', { token: a.token, note: note || null },
        { timeout: TIMEOUT_IMPORT })).data
      avvisi.successo(`Import completato: ${r.n_nuove} righe nuove`
        + (r.saldo_scritto != null ? `, saldo della carta ${formatEuro(r.saldo_scritto)} al ${formatData(r.data_saldo)}` : '')
        + (r.saldi_sostituiti ? `, ${r.saldi_sostituiti} saldi a mano sostituiti` : ''))
      onImportato()
    } catch (e) {
      setErrore(mostraErrore(e, "Errore durante l'import"))
      setLavoro(false)
    }
  }

  const footer = (
    <>
      <Button variant="secondary" onClick={onChiudi}>Annulla</Button>
      <Button onClick={conferma} disabled={!a || a.gia_importato || lavoro}>
        {lavoro && a ? 'Import in corso…' : 'Conferma import'}
      </Button>
    </>
  )

  return (
    <Modal titolo={`Importa estratto della carta — ${file.name}`} onChiudi={onChiudi} footer={footer} larghezza={820}
      chiudiSuSfondo={false}>
      <Messaggio>{errore}</Messaggio>
      {!a ? (lavoro && <Loading testo="Lettura del PDF…" />) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {a.gia_importato && (
            <Messaggio tipo="warn">Questo file è già stato importato il {formatData(a.gia_importato.data?.slice(0, 10))}:
              nessuna modifica possibile.</Messaggio>
          )}
          {a.controllo?.ok && (
            <Messaggio tipo="ok">Le righe lette tornano con i totali dell'estratto ({formatEuro(a.controllo.letto)}).</Messaggio>
          )}
          {a.avvisi.map((t, i) => <Messaggio key={i} tipo="warn">{t}</Messaggio>)}
          {a.saldi_sostituiti.length > 0 && (
            <Messaggio tipo="info">
              Il saldo della carta al {formatData(a.data_saldo)} sarà quello dell'estratto ({formatEuro(a.saldo)}):
              {' '}sostituisce i saldi inseriti a mano del {a.saldi_sostituiti.map(s => `${formatData(s.data)} (${formatEuro(s.saldo)})`).join(', ')}.
            </Messaggio>
          )}

          <div className="ui-kpi-row">
            <KpiTile label="Carta" value={a.conto.nome}
              sub={a.periodo_da ? `${formatData(a.periodo_da)} – ${formatData(a.periodo_a)}` : null} />
            <KpiTile label="Righe nel file" value={formatN(a.n_righe)} sub={`${formatN(a.n_nuove)} nuove · ${formatN(a.n_gia_presenti)} già presenti`} />
            <KpiTile label="Spese" value={formatEuro(a.totale_spese)} sub={a.totale_costi ? `+ costi carta ${formatEuro(a.totale_costi)}` : null} />
            {a.importo_dovuto != null && (
              <KpiTile label="Da addebitare" value={formatEuro(a.importo_dovuto)}
                sub={a.data_addebito ? `in banca il ${formatData(a.data_addebito)}` : null} />
            )}
            {a.totale_ricariche > 0 && <KpiTile label="Ricariche" value={formatEuro(a.totale_ricariche)} />}
            {a.formato === 'tasca' && a.saldo != null && (
              <KpiTile label="Disponibilità" value={formatEuro(a.saldo)}
                sub={a.data_saldo ? `saldo al ${formatData(a.data_saldo)}, quando è stata scaricata` : null} />
            )}
          </div>

          <Table compact maxHeight="40vh">
            <thead><tr><Th>Data</Th><Th>Descrizione</Th><Th>Carta</Th><Th>Tipo</Th><Th num>Importo</Th></tr></thead>
            <tbody>
              {a.righe.map((r, i) => (
                <tr key={i} className={r.nuova ? undefined : 'ui-riga-attenuata'}>
                  <Td style={{ whiteSpace: 'nowrap' }}>{formatData(r.data_operazione)}</Td>
                  <Td>
                    {r.descrizione}
                    {r.valuta && <span className="ui-text-muted"> · {r.importo_valuta?.toLocaleString('it-IT', { minimumFractionDigits: 2 })} {r.valuta}</span>}
                  </Td>
                  <Td muted>{r.carta || '—'}</Td>
                  <Td muted>{TIPI[r.tipo] || r.tipo}</Td>
                  <Td num style={r.importo < 0 ? { color: colors.success } : undefined}>{formatEuro(r.importo)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <p className="ui-text-muted" style={{ margin: 0 }}>
            In grigio le righe già caricate da un altro file. Importi negativi = accrediti, storni o ricariche.
          </p>
          <Field label="Note (facoltative)"><Input value={note} onChange={e => setNote(e.target.value)} /></Field>
        </div>
      )}
    </Modal>
  )
}

export default function ImportCarte({ permessi, onCambio }) {
  const [storico, setStorico] = useState(null)
  const [file, setFile] = useState(null)
  const avvisi = useAvvisi()
  const conferma = useConferma()
  const ridotto = useRidotto(storico, 6)

  const carica = useCallback(async () => {
    try { setStorico((await api.get('/tesoreria/carte/import')).data) } catch (e) { avvisi.errore(mostraErrore(e)) }
  }, [avvisi])
  useEffect(() => { carica() }, [carica])

  async function elimina(i) {
    if (!(await conferma({
      titolo: `Eliminare l'import di «${i.nome_file}»?`,
      messaggio: `Spariscono le ${i.n_collegate} righe che questo file ha inserito per primo e il saldo della carta che ha `
        + 'scritto; le fatture pagate con quelle spese tornano da pagare. I saldi inseriti a mano che aveva sostituito '
        + 'non tornano. Per riavere tutto va ricaricato il file.',
      confermaLabel: 'Elimina import', pericolo: true,
    }))) return
    try {
      const r = (await api.delete(`/tesoreria/carte/import/${i.id}`, { params: { conferma: true } })).data
      avvisi.successo(`Import eliminato: ${r.righe_eliminate} righe, ${r.saldi_eliminati} saldi`)
      carica(); onCambio()
    } catch (e) { avvisi.errore(mostraErrore(e)) }
  }

  return (
    <Card title="Estratti conto delle carte (PDF)">
      {permessi.puo_importare && (
        <DropZone accept=".pdf" icona="💳" onFile={setFile}
          titolo="Trascina qui l'estratto conto PDF di una carta o clicca per sceglierlo"
          sottotitolo="American Express, Carta BCC e lista movimenti della prepagata: la carta si riconosce dal contenuto. Le righe già caricate vengono saltate." />
      )}
      <div style={{ marginTop: permessi.puo_importare ? 12 : 0 }}>
        {!storico ? <Loading /> : storico.length === 0 ? <StatoVuoto>Nessun estratto delle carte importato.</StatoVuoto> : (
          <Table compact>
            <thead>
              <tr>
                <Th>Carta</Th><Th>Chiusura</Th><Th>Periodo</Th><Th num>Spese</Th><Th num>Da addebitare</Th>
                <Th num>Righe nuove</Th><Th>File</Th><Th></Th>
              </tr>
            </thead>
            <tbody>
              {ridotto.visibili.map(i => (
                <tr key={i.id}>
                  <Td>{i.conto_nome}</Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>{i.data_chiusura ? formatData(i.data_chiusura) : '—'}</Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>{formatData(i.periodo_da)} – {formatData(i.periodo_a)}</Td>
                  <Td num>{formatEuro(i.totale_spese)}</Td>
                  <Td num>{i.importo_dovuto != null ? formatEuro(i.importo_dovuto) : '—'}</Td>
                  <Td num>{formatN(i.n_nuove)}{i.n_gia_presenti > 0 && <span className="ui-text-muted"> (+{i.n_gia_presenti})</span>}</Td>
                  <Td>
                    {i.nome_file}
                    {i.avvisi.length > 0 && <> <Badge tono="warn" title={i.avvisi.join('\n')}>avvisi</Badge></>}
                  </Td>
                  <Td style={{ whiteSpace: 'nowrap' }}>
                    {i.ha_file && (
                      <Button size="sm" variant="ghost"
                        onClick={() => scarica(`/tesoreria/carte/import/${i.id}/file`, {}, i.nome_file).catch(e => avvisi.errore(mostraErrore(e)))}>
                        PDF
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
      </div>
      {file && <ModaleAnteprimaCarta file={file} onChiudi={() => setFile(null)}
        onImportato={() => { setFile(null); carica(); onCambio() }} />}
    </Card>
  )
}
