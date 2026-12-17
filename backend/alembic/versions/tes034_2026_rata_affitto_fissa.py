"""Cash Flow: percentuale fissa sulle rate d'affitto (l'ultima rata non chiude il 100% se scritta a mano).

Revision ID: tes034_2026
Revises: tes033_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes034_2026'
down_revision = 'tes033_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tesoreria_rate_affitto",
                  sa.Column("percentuale_fissa", sa.Boolean(), nullable=False, server_default=sa.text("false")))


def downgrade():
    op.drop_column("tesoreria_rate_affitto", "percentuale_fissa")
