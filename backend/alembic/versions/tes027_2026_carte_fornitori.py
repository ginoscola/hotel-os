"""Tesoreria v4.47.0: attribuzione delle spese con carta ai fornitori (scelte a mano e nomi in carta imparati)

Revision ID: tes027_2026
Revises: tes026_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes027_2026'
down_revision = 'tes026_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tesoreria_carte_spese_fornitore",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("spesa_id", sa.Integer(), sa.ForeignKey("tesoreria_carte_spese.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("piva", sa.String(30), nullable=True),
        sa.Column("utente_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_tesoreria_carte_spese_fornitore_piva", "tesoreria_carte_spese_fornitore", ["piva"])
    op.create_table(
        "tesoreria_carte_nomi",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("nome", sa.String(100), nullable=False, unique=True),
        sa.Column("piva", sa.String(30), nullable=True),
        sa.Column("esempio", sa.String(300), nullable=True),
        sa.Column("utente_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("tesoreria_carte_nomi")
    op.drop_index("ix_tesoreria_carte_spese_fornitore_piva", table_name="tesoreria_carte_spese_fornitore")
    op.drop_table("tesoreria_carte_spese_fornitore")
