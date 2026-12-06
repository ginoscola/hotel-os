"""Cash Flow: categoria «Restituzioni a clienti» (caparre rese, conti errati, cauzioni) e regola sulla causale.

Le restituzioni ai clienti sono rimborsi di pagamenti anticipati, non pagamenti a fornitori: finivano in «Fornitori –
bonifici» e, per somiglianza del nome del cliente, negli estratti conto dei fornitori. La regola (uscite con
"RESTITU"/"RISTITU" nella descrizione) ha priorità 85, prima di tassa di soggiorno, affitti e OTA ("penale
booking.com"). I movimenti già importati si riclassificano con `ricalcola_categorie()` (non tocca quelli scelti a mano).

Revision ID: tes028_2026
Revises: tes027_2026
"""
import json

from alembic import op

revision = 'tes028_2026'
down_revision = 'tes027_2026'
branch_labels = None
depends_on = None

VALORI = ["RESTITU", "RISTITU"]      # 'restituzione', 'restituzioe', 'ristituzione' (refusi visti nelle causali)
PRIORITA = 85


def upgrade():
    op.execute("""INSERT INTO tesoreria_categorie (codice, nome, tipo, ordine)
                  VALUES ('restituzioni_clienti', 'Restituzioni a clienti', 'uscita', 2)""")
    op.execute("""INSERT INTO tesoreria_regole (categoria_id, priorita, campo, operatore, valori, segno, attiva, note)
                  SELECT id, """ + str(PRIORITA) + """, 'descrizione', 'contiene', '""" + json.dumps(VALORI) + """'::json,
                         'uscita', true,
                         'Caparre e conti resi ai clienti: rimborsi di pagamenti anticipati, non fornitori'
                  FROM tesoreria_categorie WHERE codice = 'restituzioni_clienti'""")


def downgrade():
    op.execute("""UPDATE tesoreria_movimenti SET categoria_id = (SELECT id FROM tesoreria_categorie
                  WHERE codice = 'fornitori_bonifici'), categoria_manuale = false WHERE categoria_id =
                  (SELECT id FROM tesoreria_categorie WHERE codice = 'restituzioni_clienti')""")
    op.execute("""DELETE FROM tesoreria_regole WHERE categoria_id =
                  (SELECT id FROM tesoreria_categorie WHERE codice = 'restituzioni_clienti')""")
    op.execute("DELETE FROM tesoreria_categorie WHERE codice = 'restituzioni_clienti'")
