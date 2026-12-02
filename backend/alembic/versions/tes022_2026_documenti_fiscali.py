"""Tesoreria — documenti fiscali in PDF letti da HotelOS e archiviati (v4.41.0).

Revision ID: tes022_2026
Revises: apikey001_2026
"""
from alembic import op
import sqlalchemy as sa

revision = 'tes022_2026'
down_revision = 'apikey001_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tesoreria_documenti_fiscali',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('nome_file', sa.String(255), nullable=False),
        sa.Column('percorso', sa.String(500), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('firma', sa.String(64), nullable=False, unique=True),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('descrizione', sa.String(255), nullable=False),
        sa.Column('anno_imposta', sa.Integer(), nullable=True),
        sa.Column('data_presentazione', sa.Date(), nullable=True),
        sa.Column('quadro', sa.String(20), nullable=True),
        sa.Column('valori', sa.JSON(), nullable=True),
        sa.Column('stato', sa.String(20), nullable=False),
        sa.Column('motivo', sa.Text(), nullable=True),
        sa.Column('esito', sa.JSON(), nullable=True),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('archiviato_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_table('tesoreria_documenti_fiscali')
