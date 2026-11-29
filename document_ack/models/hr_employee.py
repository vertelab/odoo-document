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


class HrEmployee(models.Model):
    """Which acknowledgement groups this person belongs to."""

    _inherit = "hr.employee"

    ack_role_ids = fields.Many2many(
        "document.ack.role", string="Document roles",
        help="Staff groups this person belongs to. Decides which documents "
             "the coverage query expects an acknowledgement for.",
    )
    acknowledgement_ids = fields.One2many(
        "document.acknowledgement", "employee_id",
        string="Document acknowledgements",
    )
    ack_stale_count = fields.Integer(
        compute="_compute_ack_stale_count", string="Outdated documents",
    )

    @api.depends("acknowledgement_ids.is_stale")
    def _compute_ack_stale_count(self):
        for employee in self:
            employee.ack_stale_count = len(
                employee.acknowledgement_ids.filtered("is_stale"))
