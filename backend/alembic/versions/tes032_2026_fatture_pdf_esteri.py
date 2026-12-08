"""Cash Flow: PDF delle fatture originali dei fornitori esteri allegati alle autofatture (TD17–19).

Revision ID: tes032_2026
Revises: apikey002_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes032_2026'
down_revision = 'apikey002_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tesoreria_fatture_pdf",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("fattura_id", sa.Integer(), sa.ForeignKey("tesoreria_fatture.id", ondelete="CASCADE"), nullable=False),
        sa.Column("nome_file", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("percorso", sa.String(500), nullable=False),
        sa.Column("dimensione", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("abbinamento", sa.String(12), nullable=False, server_default="automatico"),
        sa.Column("utente_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("sha256"),
    )
    op.create_index("ix_tesoreria_fatture_pdf_fattura_id", "tesoreria_fatture_pdf", ["fattura_id"])


def downgrade():
    op.drop_index("ix_tesoreria_fatture_pdf_fattura_id", table_name="tesoreria_fatture_pdf")
    op.drop_table("tesoreria_fatture_pdf")
