"""prenotazioni escluse: cancellate a mano, gli import successivi le scartano

Revision ID: prenot010_2026
Revises: prenot009_2026
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "prenot010_2026"
down_revision = "prenot009_2026"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "prenotazioni_escluse",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("is_test", sa.Boolean(), nullable=False),
        sa.Column("hotel_code", sa.String(20), nullable=False),
        sa.Column("numero_prenotazione", sa.String(50), nullable=False),
        sa.Column("tipo_camera", sa.String(255), nullable=False),
        sa.Column("cliente", sa.String(255), nullable=False),
        sa.Column("arrivo", sa.Date(), nullable=True),
        sa.Column("importo", sa.Float(), nullable=False),
        sa.Column("canale", sa.String(50), nullable=False),
        sa.Column("escluso_da", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("is_test", "hotel_code", "numero_prenotazione", "tipo_camera",
                            name="uq_prenotazione_esclusa"),
    )
    # Le due prove Welcome eliminate a mano il 09/12/2026 (Club Hotel, senza camera assegnata)
    op.execute("""
        INSERT INTO prenotazioni_escluse
            (is_test, hotel_code, numero_prenotazione, tipo_camera, cliente, arrivo, importo, canale)
        VALUES
            (false, 'CLB', '6255', '', 'Prova Welcome', '2027-06-02', 408.0, 'Club Booking Engine'),
            (false, 'CLB', '6262', '', 'Prova Welcome', '2027-08-07', 5012.0, 'Mr Preno')
    """)


def downgrade():
    op.drop_table("prenotazioni_escluse")
