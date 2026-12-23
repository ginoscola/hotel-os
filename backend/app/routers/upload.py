"""Router FastAPI — import Revenue: passato a HotelOS v5 il 23/12/2026 (un modulo, un proprietario).

Gli indirizzi restano e rispondono 410 con il rimando, così chi li chiama (pagine aperte, script) sa dove andare.
Logica e storia dell'import: `app/services/file_parser.py` (copiato in v5) e git log di questo file.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.auth import richiedi_admin

router = APIRouter(prefix="/upload", tags=["upload"], dependencies=[Depends(richiedi_admin)])

URL_IMPORT_V5 = "https://hotelos5.kmdimare-hub.com/m/revenue/import"
MESSAGGIO_SPOSTATO = f"L'importazione Revenue è passata a HotelOS v5: {URL_IMPORT_V5}"


def spostato_in_v5() -> None:
    raise HTTPException(status_code=410, detail=MESSAGGIO_SPOSTATO)


@router.post("/coppia/{hotel_code}")
def upload_coppia_file(hotel_code: str):
    """Spostato in HotelOS v5 (410)."""
    spostato_in_v5()


@router.post("/bulk")
def upload_bulk():
    """Spostato in HotelOS v5 (410). L'import massivo da cartella non è stato portato (deciso dall'utente)."""
    spostato_in_v5()
