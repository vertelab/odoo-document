# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Management Solution
#    Copyright (C) 2026- Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

"""`.eml` as a read-only viewer in DMS.

Mirrors what `dms_collabora` and `dms_excalidraw` do — a computed capability
field and an action returning `act_url` — so whatever reads the capability
table in `dms_excalidraw` finds a working entry without knowing which module
serves the format.

The capability is a VIEWER, not an editor: a `.eml` is read, not edited. It
therefore lives in its own branch of the capability table and never in
`OFFICE_BACKENDS` — a viewer must not shadow an office editor.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

EML_EXTENSION = "eml"


class DmsFile(models.Model):
    _inherit = "dms.file"

    can_open_in_eml = fields.Boolean(
        string="Can open in Email viewer",
        compute="_compute_can_open_in_eml",
    )

    @api.depends("extension")
    def _compute_can_open_in_eml(self):
        for record in self:
            extension = (record.extension or "").lower().lstrip(".")
            record.can_open_in_eml = extension == EML_EXTENSION

    def open_in_eml_action(self):
        """Return an `ir.actions.act_url` that opens this `.eml` in the viewer.

        The URL points at the host page `/dms_eml/view/<id>` served by Odoo —
        the page needs the session and the directory access check, neither of
        which an external service has (same reasoning as the whiteboard page).
        """
        self.ensure_one()
        if not self.can_open_in_eml:
            raise UserError(
                _(
                    "“%(name)s” cannot be opened in the Email viewer: its "
                    "extension is “%(extension)s”.",
                    name=self.name,
                    extension=self.extension or _("none"),
                )
            )

        _logger.info("dms_eml: opening dms.file %s in the Email viewer", self.id)
        return {
            "type": "ir.actions.act_url",
            "url": "/dms_eml/view/%s" % self.id,
            "target": "new",
        }
