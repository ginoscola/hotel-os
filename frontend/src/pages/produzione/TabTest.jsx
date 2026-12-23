import SpostatoInV5 from '../../components/SpostatoInV5.jsx'
import { URL_IMPORT_PRODUZIONE_V5 } from './TabImport'

// Gestione dei dati di test passata a HotelOS v5 con l'import il 23/12/2026 (storia nel git log di questo file)
export default function TabTest() {
  return (
    <SpostatoInV5 cosa="La gestione dei dati di test di Statistiche Produzione"
      url={URL_IMPORT_PRODUZIONE_V5.replace('/import', '/dati-test')} dati="Report, analisi ed export" />
  )
}
