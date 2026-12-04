"""Tesoreria — estratti conto dei fornitori: anni che ripartono da zero (saldo precedente considerato chiuso) (v4.44.0).

Revision ID: tes025_2026
Revises: tes024_2026
"""
from alembic import op
import sqlalchemy as sa

revision = 'tes025_2026'
down_revision = 'tes024_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tesoreria_estratto_chiusure',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('piva', sa.String(30), nullable=False),
        sa.Column('anno', sa.Integer(), nullable=False),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint('piva', 'anno', name='uq_tesoreria_estratto_chiusura'),
    )


def downgrade():
    op.drop_table('tesoreria_estratto_chiusure')
