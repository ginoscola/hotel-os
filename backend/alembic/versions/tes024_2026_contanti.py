"""Tesoreria — pagamenti in contanti: uscite della Cassa di Corrispettivi collegate a fornitore e scadenze (v4.43.0).

Revision ID: tes024_2026
Revises: tes023_2026
"""
from alembic import op
import sqlalchemy as sa

revision = 'tes024_2026'
down_revision = 'tes023_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tesoreria_contanti',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('cassa_movimento_id', sa.Integer(), sa.ForeignKey('cassa_movimenti.id', ondelete='CASCADE'),
                  nullable=False, unique=True),
        sa.Column('piva', sa.String(30), nullable=False),
        sa.Column('fornitore', sa.String(200), nullable=False),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_tesoreria_contanti_piva', 'tesoreria_contanti', ['piva'])
    op.create_table(
        'tesoreria_contanti_scadenze',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('contanti_id', sa.Integer(), sa.ForeignKey('tesoreria_contanti.id', ondelete='CASCADE'), nullable=False),
        sa.Column('chiave', sa.String(160), nullable=False, unique=True),
        sa.Column('codice_fornitore', sa.String(20), nullable=True),
        sa.Column('numero_documento', sa.String(40), nullable=True),
        sa.Column('data_documento', sa.Date(), nullable=True),
        sa.Column('data_scadenza', sa.Date(), nullable=True),
        sa.Column('importo', sa.Numeric(14, 2), nullable=False),
    )
    op.create_index('ix_tesoreria_contanti_scadenze_contanti_id', 'tesoreria_contanti_scadenze', ['contanti_id'])


def downgrade():
    op.drop_table('tesoreria_contanti_scadenze')
    op.drop_table('tesoreria_contanti')
