"""Cash Flow: scheda ISA (rilevazione dati per lo studio) — valori a mano e versamenti della tassa di soggiorno.

Revision ID: tes033_2026
Revises: prenot010_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes033_2026'
down_revision = 'prenot010_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tesoreria_isa_valori",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("anno", sa.Integer(), nullable=False),
        sa.Column("struttura_code", sa.String(3), nullable=False),
        sa.Column("voce", sa.String(40), nullable=False),
        sa.Column("valore", sa.Numeric(14, 2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("anno", "struttura_code", "voce", name="uq_tesoreria_isa_valore"),
    )
    op.create_table(
        "tesoreria_isa_versamenti",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("movimento_id", sa.Integer(), sa.ForeignKey("tesoreria_movimenti.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("struttura_code", sa.String(3), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("tesoreria_isa_versamenti")
    op.drop_table("tesoreria_isa_valori")
