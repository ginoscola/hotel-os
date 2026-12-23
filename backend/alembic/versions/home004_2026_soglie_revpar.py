"""home004 — Soglie del RevPAR per la Home di HotelOS v5 (stagione e maggio-settembre).

Solo dati, nessuna modifica allo schema. La Home v5 mostra il RevPAR di stagione e mese per mese con il proprio
semaforo (deciso con l'utente il 23/12/2026); la Home classica non usa queste righe.
Valori di partenza con lo stesso criterio di home003 (verde da circa il valore 2026 del gruppo, rosso sotto
circa l'85%), da affinare nella pagina Soglie della Home v5.

Revision ID: home004_2026
Revises: upl001_2026
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = 'home004_2026'
down_revision = 'upl001_2026'
branch_labels = None
depends_on = None

# (mese, soglia_rossa, soglia_arancione) — RevPAR del gruppo 2026: stagione 56, mag 27, giu 36, lug 64, ago 92, set 35
SOGLIE_REVPAR = [(None, 48, 56), (5, 23, 27), (6, 31, 36), (7, 54, 64), (8, 78, 92), (9, 30, 35)]


def upgrade():
    conn = op.get_bind()
    for mese, rossa, arancione in SOGLIE_REVPAR:
        conn.execute(sa.text("""
            INSERT INTO dashboard_kpi_soglie
                (kpi_code, hotel_code, mese, direzione, unita, target, soglia_rossa, soglia_arancione, ordine)
            SELECT 'revpar', NULL, :mese, 'alto_meglio', 'euro', NULL, :rossa, :arancione, COALESCE(:mese, 0)
            WHERE NOT EXISTS (SELECT 1 FROM dashboard_kpi_soglie
                              WHERE kpi_code = 'revpar' AND hotel_code IS NULL AND mese IS NOT DISTINCT FROM :mese)
        """), {'mese': mese, 'rossa': rossa, 'arancione': arancione})


def downgrade():
    op.execute("DELETE FROM dashboard_kpi_soglie WHERE kpi_code = 'revpar' AND hotel_code IS NULL")
