import { Card, Messaggio, PageHeader } from './ui'

const URL_IMPORT_V5 = 'https://hotelos5.kmdimare-hub.com/m/revenue/import'

/** Rimando per le funzioni passate a HotelOS v5 (un modulo, un proprietario): qui si leggono, là si modificano.
 *  Senza `titolo` niente intestazione (dentro una scheda che ce l'ha già). */
export default function SpostatoInV5({
  titolo, cosa, url = URL_IMPORT_V5, dati = 'Dashboard, export e confronti', messaggio, etichetta = "Apri l'importazione in HotelOS v5",
}) {
  return (
    <div>
      {titolo && <PageHeader title={titolo} />}
      <Card style={{ maxWidth: 640 }}>
        <Messaggio tipo="info">
          {messaggio ?? <>
            {cosa} è passata a <strong>HotelOS v5</strong> il 23/12/2026: i file si caricano solo lì. {dati} di
            questa versione continuano a mostrare gli stessi dati.
          </>}
        </Messaggio>
        <p style={{ margin: '12px 0 0' }}>
          <a href={url} target="_blank" rel="noopener noreferrer" className="ui-btn ui-btn-primary">
            {etichetta}
          </a>
        </p>
      </Card>
    </div>
  )
}
