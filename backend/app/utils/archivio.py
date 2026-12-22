"""Archivio dei file caricati (originali degli import), condiviso tra i moduli.

Cartella base: `HOTELOS_UPLOADS_DIR` (in produzione `/srv/progetti/hotelos-dati/uploads`, fuori dal progetto
perché la usa anche HotelOS v5), altrimenti `uploads/` nella radice del progetto.
Nel DB i percorsi si salvano **relativi alla cartella del modulo** (es. `banca/2025/1_export.xml` sotto
`tesoreria/`), così spostare la cartella non rompe nulla. `risolvi()` accetta anche i percorsi assoluti
salvati prima della migrazione 2026-12-22.
"""

import os
from pathlib import Path
from typing import Optional

_RADICE_PROGETTO = Path(__file__).resolve().parents[3]


def uploads_dir() -> Path:
    """Cartella base dei file caricati. Letta a ogni chiamata (i test la ridirigono via env)."""
    return Path(os.getenv("HOTELOS_UPLOADS_DIR") or (_RADICE_PROGETTO / "uploads"))


def relativo(percorso: Path, base: Path) -> str:
    """Percorso da salvare nel DB: relativo a `base` (la cartella del modulo)."""
    return str(Path(percorso).relative_to(base))


def risolvi(valore: Optional[str], base: Path) -> Optional[Path]:
    """Percorso su disco di un valore salvato nel DB (relativo a `base`, o assoluto se vecchio). None se vuoto."""
    if not valore:
        return None
    p = Path(valore)
    return p if p.is_absolute() else base / p


def esiste(valore: Optional[str], base: Path) -> bool:
    p = risolvi(valore, base)
    return bool(p and p.exists())
