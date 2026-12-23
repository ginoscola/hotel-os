"""home005 — Soglie di luglio e agosto più alte, e ADR/RevPAR per struttura (deciso con l'utente il 23/12/2026).

Solo dati, nessuna modifica allo schema. Giudizio dell'utente sulla stagione 2026: buona occupazione, ma ADR bassi
per Club e International (soprattutto ad agosto); agosto negativo in tutte le strutture, luglio negativo per Club e
International e leggermente positivo per Du Parc. Le soglie del gruppo restavano verdi: si alzano quelle di luglio
e agosto del gruppo e, poiché l'ADR del Du Parc è circa il doppio degli altri due, si aggiungono soglie per
struttura di ADR e RevPAR (la riga dell'hotel vince su quella del gruppo). Le soglie valgono per ogni anno.

Revision ID: home005_2026
Revises: home004_2026
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = 'home005_2026'
down_revision = 'home004_2026'
branch_labels = None
depends_on = None

# (kpi_code, mese, soglia_rossa, soglia_arancione) del gruppo (hotel_code NULL)
GRUPPO_NUOVE = [
    ('adr', 7, 85, 95), ('revpar', 7, 65, 75),
    ('occupancy', 8, 85, 90), ('adr', 8, 115, 125), ('revpar', 8, 100, 115),
]
GRUPPO_PRIMA = [
    ('adr', 7, 70, 80), ('revpar', 7, 54, 64),
    ('occupancy', 8, 75, 85), ('adr', 8, 90, 100), ('revpar', 8, 78, 92),
]
# (hotel_code, kpi_code, mese, soglia_rossa, soglia_arancione)
PER_HOTEL = [
    ('DPH', 'adr', 7, 115, 125), ('DPH', 'revpar', 7, 75, 85),
    ('DPH', 'adr', 8, 150, 165), ('DPH', 'revpar', 8, 128, 150),
] + [
    (hc, kpi, mese, rossa, verde)
    for hc in ('CLB', 'INT')
    for kpi, mese, rossa, verde in [('adr', 7, 75, 85), ('revpar', 7, 56, 68), ('adr', 8, 100, 110),
                                    ('revpar', 8, 88, 100)]
]


def _aggiorna_gruppo(conn, valori):
    for kpi, mese, rossa, arancione in valori:
        conn.execute(sa.text("""
            UPDATE dashboard_kpi_soglie SET soglia_rossa = :rossa, soglia_arancione = :arancione
            WHERE kpi_code = :kpi AND hotel_code IS NULL AND mese = :mese
        """), {'kpi': kpi, 'mese': mese, 'rossa': rossa, 'arancione': arancione})


def upgrade():
    conn = op.get_bind()
    _aggiorna_gruppo(conn, GRUPPO_NUOVE)
    for hc, kpi, mese, rossa, arancione in PER_HOTEL:
        conn.execute(sa.text("""
            INSERT INTO dashboard_kpi_soglie
                (kpi_code, hotel_code, mese, direzione, unita, target, soglia_rossa, soglia_arancione, ordine)
            SELECT :kpi, :hc, :mese, 'alto_meglio', 'euro', NULL, :rossa, :arancione, :mese
            WHERE NOT EXISTS (SELECT 1 FROM dashboard_kpi_soglie
                              WHERE kpi_code = :kpi AND hotel_code = :hc AND mese = :mese)
        """), {'kpi': kpi, 'hc': hc, 'mese': mese, 'rossa': rossa, 'arancione': arancione})


def downgrade():
    conn = op.get_bind()
    for hc, kpi, mese, _r, _a in PER_HOTEL:
        conn.execute(sa.text("DELETE FROM dashboard_kpi_soglie WHERE kpi_code = :kpi AND hotel_code = :hc "
                             "AND mese = :mese"), {'kpi': kpi, 'hc': hc, 'mese': mese})
    _aggiorna_gruppo(conn, GRUPPO_PRIMA)
