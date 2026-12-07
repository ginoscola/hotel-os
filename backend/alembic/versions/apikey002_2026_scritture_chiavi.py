"""Chiavi API: scritture consentite alla singola chiave (es. utenze di Statistiche Produzione) (v4.56.0).

Revision ID: apikey002_2026
Revises: tes031_2026
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'apikey002_2026'
down_revision = 'tes031_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('api_keys', sa.Column('scritture', postgresql.ARRAY(sa.String(length=50)), nullable=False,
                                        server_default='{}'))


def downgrade():
    op.drop_column('api_keys', 'scritture')
