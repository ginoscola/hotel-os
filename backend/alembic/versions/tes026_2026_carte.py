"""Tesoreria — estratti conto PDF delle carte (Amex, BCC, prepagata TASCA): import e singole spese (v4.46.0).

Revision ID: tes026_2026
Revises: tes025_2026
"""
from alembic import op
import sqlalchemy as sa

revision = 'tes026_2026'
down_revision = 'tes025_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tesoreria_conti', sa.Column('formato_estratto', sa.String(10), nullable=True))
    op.create_unique_constraint('tesoreria_conti_formato_estratto_key', 'tesoreria_conti', ['formato_estratto'])
    # carte già presenti (seme tes001): formato dei loro PDF
    op.execute("UPDATE tesoreria_conti SET formato_estratto = 'amex' WHERE codice = 'AMEX'")
    op.execute("UPDATE tesoreria_conti SET formato_estratto = 'bcc' WHERE codice = 'CARTA_BCC'")
    op.execute("UPDATE tesoreria_conti SET formato_estratto = 'tasca' WHERE codice = 'TASCA'")

    op.create_table(
        'tesoreria_carte_import',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('conto_id', sa.Integer(), sa.ForeignKey('tesoreria_conti.id'), nullable=False),
        sa.Column('formato', sa.String(10), nullable=False),
        sa.Column('nome_file', sa.String(255), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('percorso', sa.String(500), nullable=True),
        sa.Column('data_chiusura', sa.Date(), nullable=True),
        sa.Column('periodo_da', sa.Date(), nullable=True),
        sa.Column('periodo_a', sa.Date(), nullable=True),
        sa.Column('importo_dovuto', sa.Numeric(14, 2), nullable=True),
        sa.Column('data_addebito', sa.Date(), nullable=True),
        sa.Column('n_righe', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('n_nuove', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('n_gia_presenti', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('totale_spese', sa.Numeric(14, 2), nullable=False, server_default='0'),
        sa.Column('avvisi', sa.JSON(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('utente_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_tesoreria_carte_import_sha256', 'tesoreria_carte_import', ['sha256'])
    op.create_table(
        'tesoreria_carte_spese',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('conto_id', sa.Integer(), sa.ForeignKey('tesoreria_conti.id'), nullable=False),
        sa.Column('import_id', sa.Integer(), sa.ForeignKey('tesoreria_carte_import.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('data_operazione', sa.Date(), nullable=False),
        sa.Column('data_registrazione', sa.Date(), nullable=True),
        sa.Column('descrizione', sa.String(300), nullable=False),
        sa.Column('importo', sa.Numeric(14, 2), nullable=False),
        sa.Column('importo_valuta', sa.Numeric(14, 2), nullable=True),
        sa.Column('valuta', sa.String(3), nullable=True),
        sa.Column('tipo', sa.String(10), nullable=False),
        sa.Column('carta', sa.String(60), nullable=True),
        sa.Column('impronta', sa.String(64), nullable=False),
        sa.UniqueConstraint('conto_id', 'impronta', name='uq_tesoreria_carte_spese_impronta'),
    )
    op.create_index('ix_tesoreria_carte_spese_conto_id', 'tesoreria_carte_spese', ['conto_id'])
    op.create_index('ix_tesoreria_carte_spese_import_id', 'tesoreria_carte_spese', ['import_id'])
    op.add_column('tesoreria_saldi', sa.Column('carte_import_id', sa.Integer(),
                                               sa.ForeignKey('tesoreria_carte_import.id', ondelete='SET NULL'),
                                               nullable=True))


def downgrade():
    op.drop_column('tesoreria_saldi', 'carte_import_id')
    op.drop_table('tesoreria_carte_spese')
    op.drop_table('tesoreria_carte_import')
    op.drop_constraint('tesoreria_conti_formato_estratto_key', 'tesoreria_conti', type_='unique')
    op.drop_column('tesoreria_conti', 'formato_estratto')
