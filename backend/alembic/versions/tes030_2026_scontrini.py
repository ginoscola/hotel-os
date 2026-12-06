"""Cash Flow: spese con carta e pagamenti in contanti documentati da scontrino (nessuna fattura elettronica).

- `tesoreria_carte_spese_fornitore.scontrino` (NULL = come il nome in carta, True/False scelto a mano);
- `tesoreria_carte_nomi.scontrino` («di solito scontrino»: supermercati, piccoli negozi);
- `tesoreria_contanti.scontrino` (uscita di Cassa pagata a un fornitore senza fattura).
Nell'estratto del fornitore lo scontrino è una riga in Avere di pari importo che pareggia il pagamento.

Revision ID: tes030_2026
Revises: tes029_2026
"""
import sqlalchemy as sa
from alembic import op

revision = 'tes030_2026'
down_revision = 'tes029_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tesoreria_carte_spese_fornitore', sa.Column('scontrino', sa.Boolean(), nullable=True))
    op.add_column('tesoreria_carte_nomi', sa.Column('scontrino', sa.Boolean(), nullable=False,
                                                    server_default='false'))
    op.add_column('tesoreria_contanti', sa.Column('scontrino', sa.Boolean(), nullable=False, server_default='false'))


def downgrade():
    op.drop_column('tesoreria_contanti', 'scontrino')
    op.drop_column('tesoreria_carte_nomi', 'scontrino')
    op.drop_column('tesoreria_carte_spese_fornitore', 'scontrino')
