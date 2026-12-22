"""File caricati: percorsi nel DB relativi alla cartella del modulo (non più assoluti).

Prima: `/srv/progetti/hotel-os/uploads/tesoreria/banca/2025/1_x.xml`; dopo: `banca/2025/1_x.xml`
(relativo a `tesoreria/`, o a `usali_contabile/` per USALI). Serve a spostare la cartella uploads fuori dal
progetto (`HOTELOS_UPLOADS_DIR`, condivisa con HotelOS v5). Solo dati, nessuna modifica allo schema.
Il codice (`app/utils/archivio.py`) legge entrambe le forme.

Revision ID: upl001_2026
Revises: tes035_2026
"""
import os
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = 'upl001_2026'
down_revision = 'tes035_2026'
branch_labels = None
depends_on = None

COLONNE = [
    ("tesoreria_import", "percorso", "tesoreria"),
    ("tesoreria_scad_import", "percorso", "tesoreria"),
    ("tesoreria_fatture_import", "percorso", "tesoreria"),
    ("tesoreria_carte_import", "percorso", "tesoreria"),
    ("tesoreria_fatture_pdf", "percorso", "tesoreria"),
    ("usali_import", "percorso_xlsx", "usali_contabile"),
    ("usali_import", "percorso_csv", "usali_contabile"),
]


def upgrade():
    for tabella, colonna, cartella in COLONNE:
        op.execute(sa.text(
            f"UPDATE {tabella} SET {colonna} = regexp_replace({colonna}, :schema, '') "
            f"WHERE {colonna} LIKE :filtro"
        ).bindparams(schema=f"^.*/uploads/{cartella}/", filtro=f"/%/uploads/{cartella}/%"))


def downgrade():
    base = Path(os.getenv("HOTELOS_UPLOADS_DIR") or (Path(__file__).resolve().parents[3] / "uploads"))
    for tabella, colonna, cartella in COLONNE:
        op.execute(sa.text(
            f"UPDATE {tabella} SET {colonna} = :prefisso || {colonna} "
            f"WHERE {colonna} IS NOT NULL AND {colonna} NOT LIKE '/%'"
        ).bindparams(prefisso=f"{base / cartella}/"))
