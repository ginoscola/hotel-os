"""Tesoreria — estratti conto dei fornitori: fornitore di un pagamento scelto a mano e note per riga (v4.43.0).

Revision ID: tes023_2026
Revises: tes022_2026
"""
from alembic import op
import sqlalchemy as sa

revision = 'tes023_2026'
down_revision = 'tes022_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tesoreria_movimenti_fornitore',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('movimento_id', sa.Integer(), sa.ForeignKey('tesoreria_movimenti.id', ondelete='CASCADE'),
                  nullable=False, unique=True),
        sa.Column('piva', sa.String(30), nullable=True),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_tesoreria_movimenti_fornitore_piva', 'tesoreria_movimenti_fornitore', ['piva'])
    op.create_table(
        'tesoreria_estratto_note',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('chiave', sa.String(200), nullable=False, unique=True),
        sa.Column('piva', sa.String(30), nullable=False),
        sa.Column('nota', sa.Text(), nullable=False),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_tesoreria_estratto_note_piva', 'tesoreria_estratto_note', ['piva'])


def downgrade():
    op.drop_table('tesoreria_estratto_note')
    op.drop_table('tesoreria_movimenti_fornitore')
