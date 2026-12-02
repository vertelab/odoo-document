# -*- coding: utf-8 -*-
"""res_model/res_id -> source (Reference).

Reference lagrar 'model,id' i en Char-kolumn. De tre gamla kolumnerna fylls i
den nya innan de tas bort, så ingen post tappar sin koppling.

source_name fanns redan och behåller sitt värde — det är den frysta kopian,
och den ska inte räknas om.

Körs före modulladdningen: när Odoo väl laddar modellen finns de gamla
kolumnerna inte längre, och då går de inte att läsa.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'document_acknowledgement'
    """)
    columns = {row[0] for row in cr.fetchall()}

    if "source" not in columns:
        cr.execute(
            "ALTER TABLE document_acknowledgement ADD COLUMN source varchar")
        _logger.info("document_ack: added the source column")

    if "res_model" in columns and "res_id" in columns:
        cr.execute("""
            UPDATE document_acknowledgement
               SET source = res_model || ',' || res_id
             WHERE source IS NULL
               AND res_model IS NOT NULL
               AND res_id IS NOT NULL
        """)
        _logger.info(
            "document_ack: filled source on %s rows from res_model/res_id",
            cr.rowcount)

    if "res_name" in columns and "source_name" in columns:
        cr.execute("""
            UPDATE document_acknowledgement
               SET source_name = res_name
             WHERE (source_name IS NULL OR source_name = '')
               AND res_name IS NOT NULL
        """)
        _logger.info(
            "document_ack: copied res_name to source_name on %s rows",
            cr.rowcount)

    # Den gamla unika constrainten pekar på kolumner som försvinner.
    cr.execute("""
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'document_acknowledgement'::regclass
          AND contype = 'u'
    """)
    for (name,) in cr.fetchall():
        cr.execute(
            'ALTER TABLE document_acknowledgement DROP CONSTRAINT "%s"' % name)
        _logger.info("document_ack: dropped constraint %s", name)

    for column in ("res_model", "res_id", "res_name"):
        if column in columns:
            cr.execute(
                "ALTER TABLE document_acknowledgement DROP COLUMN %s" % column)
            _logger.info("document_ack: dropped column %s", column)
