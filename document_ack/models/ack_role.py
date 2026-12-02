# -*- coding: utf-8 -*-
##############################################################################
#
#    Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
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

from odoo import api, fields, models


class DocumentAckRole(models.Model):
    """A group of staff that has to know a document.

    Only two roles are seeded here — all_staff and management — because they
    are the only ones that mean the same thing in every business. Trade roles
    (serving manager, Bas-U, …) belong to the trade module that knows what they
    are; seeding them here would give a construction firm a "serving manager".

    Seeded with noupdate="0" on purpose: these two are candidates for moving
    into a trade module later, and noupdate="1" would lodge them in the
    customer's database where they could not be retired.
    """

    _name = "document.ack.role"
    _description = "Document acknowledgement role"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(
        required=True, index=True,
        help="Stable identifier used in data and reports, e.g. 'all_staff'.",
    )
    sequence = fields.Integer(default=10)
    description = fields.Text(
        help="What this group has to know, and the legal basis for it.",
    )
    active = fields.Boolean(default=True)

    @api.model
    def _seed_role(self, name, code, sequence=10, description=False, **kwargs):
        """Create a role, or update it if the code already exists.

        Trade modules seed their roles with this rather than with <record>.
        A <record> is matched on xmlid, and a role created by a migration has
        no xmlid — so the second seeding would try to insert a duplicate and
        hit the unique constraint on code. Matching on code is what makes the
        seeding idempotent.
        """
        existing = self.search([("code", "=", code)], limit=1)
        vals = {
            "name": name,
            "code": code,
            "sequence": sequence,
            "description": description,
        }
        if existing:
            existing.write(vals)
            return existing.id
        return self.create(vals).id

    _sql_constraints = [
        (
            "code_uniq",
            "UNIQUE(code)",
            "En personalgrupp kan bara finnas en gång per kod. "
            "Branschroller seedas i sin branschmodul, inte i basen.",
        ),
    ]

    # ── All personal ──────────────────────────────────────────────────
    #
    # "All personal" betyder all personal — inte "de som råkat få rollen
    # tilldelad". En nyanställd har inte hunnit få några roller än, och ska
    # ändå omfattas av det som gäller alla.
    #
    # Koden all_staff är det som avgör, inte namnet: namnet är översatt och
    # kan ändras, koden är stabil och seedas av modulen.

    ALL_STAFF_CODE = "all_staff"

    @api.model
    def _all_staff_role(self):
        """Rollen som betyder all personal, eller tom recordset."""
        return self.search([("code", "=", self.ALL_STAFF_CODE)], limit=1)

    @api.model
    def _employees_for_roles(self, roles, company=None):
        """Personalen som omfattas av en uppsättning roller.

        Om all_staff finns bland rollerna returneras all personal i bolaget —
        även de utan tilldelade roller. Annars de som faktiskt har någon av
        rollerna.
        """
        Employee = self.env["hr.employee"]
        domain = [("company_id", "=", (company or self.env.company).id)]
        all_staff = self._all_staff_role()
        if all_staff and all_staff in roles:
            return Employee.search(domain)
        if not roles:
            return Employee.browse()
        return Employee.search(
            domain + [("ack_role_ids", "in", roles.ids)])
