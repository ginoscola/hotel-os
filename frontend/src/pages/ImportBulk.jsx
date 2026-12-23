import SpostatoInV5 from '../components/SpostatoInV5.jsx'

// Import massivo da cartella: non portato in v5 (deciso dall'utente il 23/12/2026); l'import Revenue è in v5
export default function ImportBulk() {
  return <SpostatoInV5 titolo="Import massivo da cartella" cosa="L'importazione Revenue" />
}
