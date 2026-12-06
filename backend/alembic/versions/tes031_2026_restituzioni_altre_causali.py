"""Cash Flow: la regola «Restituzioni a clienti» riconosce anche conti stornati e soggiorni accorciati.

Causali viste: "storno conto hotel international", "storno conto per arrivo posticipato", "rimborso partenza
anticipata" (troncato in banca a "partenza ant"). "RIMBORSO" da solo no: lo usano anche i fornitori che rendono soldi.
I movimenti già importati si riclassificano con `ricalcola_categorie()` (non tocca quelli scelti a mano).

Revision ID: tes031_2026
Revises: tes030_2026
"""
import json

from alembic import op

revision = 'tes031_2026'
down_revision = 'tes030_2026'
branch_labels = None
depends_on = None

VALORI_PRIMA = ["RESTITU", "RISTITU"]
VALORI = VALORI_PRIMA + ["STORNO CONTO", "PARTENZA ANT", "ARRIVO POSTICIP"]


def _valori(valori):
    op.execute("""UPDATE tesoreria_regole SET valori = '""" + json.dumps(valori) + """'::json
                  WHERE campo = 'descrizione' AND categoria_id =
                  (SELECT id FROM tesoreria_categorie WHERE codice = 'restituzioni_clienti')""")


def upgrade():
    _valori(VALORI)


def downgrade():
    _valori(VALORI_PRIMA)
