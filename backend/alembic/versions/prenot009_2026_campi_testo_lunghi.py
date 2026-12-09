"""prenotazioni e produzione - trattamento senza limite (tariffa assicurata BeSafe), canale/tipo camera a 255

Con la tariffa BeSafe Welcome mette nel campo Trattamento la descrizione dell'assicurazione (151 caratteri),
oltre il varchar(100): l'import delle prenotazioni falliva. Stesso campo in prod_righe (Statistiche Produzione).

Revision ID: prenot009_2026
Revises: tes032_2026
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

# v_prod_report (prod001_2026) legge prod_righe.trattamento: Postgres non cambia il tipo di una colonna usata da
# una vista, quindi va eliminata e ricreata identica (SELECT r.* si espande alle colonne di oggi).
_VISTA = """
CREATE VIEW v_prod_report AS
SELECT r.id, r.import_id, r.data_riferimento, r.data_arrivo, r.data_partenza, r.struttura_code, r.camera,
       r.tipo_camera, r.categoria_id, r.descrizione, r.sotto_descrizione, r.dettaglio_originale, r.is_riassetto,
       r.prezzo_lordo, r.prezzo_netto, r.imponibile, r.iva, r.aliquota_pct, r.quantita, r.codice_prenotazione,
       r.ospite, r.trattamento, r.canale, r.segmento, r.tipo_ospite, r.is_test, r.created_at
FROM prod_righe r
JOIN prod_categorie c ON c.id = r.categoria_id
WHERE r.is_riassetto = false AND c.includi_report = true
"""

revision = "prenot009_2026"
down_revision = "tes032_2026"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("prenotazioni_cancellate", "trattamento",
                    existing_type=sa.String(100), type_=sa.Text(), existing_nullable=True)
    op.alter_column("prenotazioni_cancellate", "canale_vendita",
                    existing_type=sa.String(100), type_=sa.String(255), existing_nullable=False)
    op.alter_column("prenotazioni_cancellate", "tipo_camera",
                    existing_type=sa.String(100), type_=sa.String(255), existing_nullable=False)
    op.execute("DROP VIEW v_prod_report")
    op.alter_column("prod_righe", "trattamento",
                    existing_type=sa.String(100), type_=sa.Text(), existing_nullable=True)
    op.execute(_VISTA)


def downgrade():
    op.execute("DROP VIEW v_prod_report")
    op.alter_column("prod_righe", "trattamento",
                    existing_type=sa.Text(), type_=sa.String(100), existing_nullable=True)
    op.execute(_VISTA)
    op.alter_column("prenotazioni_cancellate", "tipo_camera",
                    existing_type=sa.String(255), type_=sa.String(100), existing_nullable=False)
    op.alter_column("prenotazioni_cancellate", "canale_vendita",
                    existing_type=sa.String(255), type_=sa.String(100), existing_nullable=False)
    op.alter_column("prenotazioni_cancellate", "trattamento",
                    existing_type=sa.Text(), type_=sa.String(100), existing_nullable=True)
