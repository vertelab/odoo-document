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

from odoo import fields, models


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

    _sql_constraints = [
        (
            "code_uniq",
            "UNIQUE(code)",
            "En personalgrupp kan bara finnas en gång per kod. "
            "Branschroller seedas i sin branschmodul, inte i basen.",
        ),
    ]
