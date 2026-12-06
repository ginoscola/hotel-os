"""Cash Flow: modalità Check degli estratti dei fornitori, righe barrate (o tolte dal pareggio) a mano.

Revision ID: tes029_2026
Revises: tes028_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes029_2026'
down_revision = 'tes028_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tesoreria_estratto_check',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('piva', sa.String(30), nullable=False),
        sa.Column('chiave', sa.String(200), nullable=False),
        sa.Column('barrata', sa.Boolean, nullable=False),
        sa.Column('utente_id', sa.Integer, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint('piva', 'chiave', name='uq_tesoreria_estratto_check'),
    )


def downgrade():
    op.drop_table('tesoreria_estratto_check')
