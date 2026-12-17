"""Cash Flow: rate d'affitto anche in euro (importo fisso, la percentuale si ricava dal canone).

Revision ID: tes035_2026
Revises: tes034_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes035_2026'
down_revision = 'tes034_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tesoreria_rate_affitto", sa.Column("importo", sa.Numeric(14, 2), nullable=True))


def downgrade():
    op.drop_column("tesoreria_rate_affitto", "importo")
