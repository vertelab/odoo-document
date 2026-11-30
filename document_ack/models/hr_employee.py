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
    ack_total_count = fields.Integer(
        compute="_compute_ack_total_count", string="Acknowledgements",
    )
    ack_stale_count = fields.Integer(
        compute="_compute_ack_stale_count", string="Outdated documents",
    )
    ack_due_count = fields.Integer(
        compute="_compute_ack_due_count", string="To review",
        help="Documents addressed to this person's roles where no "
             "acknowledgement exists yet. Distinct from outdated: those were "
             "read once and the document has since moved on.",
    )

    @api.depends("acknowledgement_ids")
    def _compute_ack_total_count(self):
        for employee in self:
            employee.ack_total_count = len(employee.acknowledgement_ids)

    @api.depends("acknowledgement_ids.is_stale")
    def _compute_ack_stale_count(self):
        for employee in self:
            employee.ack_stale_count = len(
                employee.acknowledgement_ids.filtered("is_stale"))

    @api.depends("ack_role_ids", "acknowledgement_ids")
    def _compute_ack_due_count(self):
        """Documents the person's roles require, that they have not read.

        The count is a convenience, not a rule: it looks for documents whose
        ack_required_role_ids intersect the person's roles and where no
        acknowledgement exists at all. Outdated ones are counted separately so
        the two lists stay distinguishable.
        """
        law_model = self.env["document.law"]
        for employee in self:
            if not employee.ack_role_ids:
                employee.ack_due_count = 0
                continue
            laws = law_model.search([
                ("ack_required_role_ids", "in", employee.ack_role_ids.ids),
            ])
            read_law_ids = set(
                employee.acknowledgement_ids.filtered(
                    lambda a: a.res_model == "document.law"
                ).mapped("res_id")
            )
            employee.ack_due_count = len(
                laws.filtered(lambda l: l.id not in read_law_ids))

    # ── Smart buttons ─────────────────────────────────────────────────
    #
    # Each opens the acknowledgement list filtered to what the number counts.
    # The due list has no records yet, so it opens the form prefilled with the
    # person and the role-derived documents are left for the user to pick —
    # an empty list would be a dead end.

    def _ack_action(self, name, domain):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "document.acknowledgement",
            "view_mode": "list,form",
            "domain": domain,
            "context": {"default_employee_id": self.id},
        }

    def action_open_acknowledgements(self):
        self.ensure_one()
        return self._ack_action(
            "Kvitteringar — %s" % self.name,
            [("employee_id", "=", self.id)],
        )

    def action_open_acknowledgements_stale(self):
        self.ensure_one()
        return self._ack_action(
            "Utdaterade — %s" % self.name,
            [("employee_id", "=", self.id), ("is_stale", "=", True)],
        )

    def action_open_acknowledgements_due(self):
        """Open the documents this person's roles require but has not read.

        Returns the law list rather than an empty acknowledgement list: the
        point is to show what is missing, and a missing record cannot be
        listed.
        """
        self.ensure_one()
        if not self.ack_role_ids:
            return self._ack_action(
                "Att granska — %s" % self.name,
                [("employee_id", "=", self.id)],
            )
        read_law_ids = self.acknowledgement_ids.filtered(
            lambda a: a.res_model == "document.law"
        ).mapped("res_id")
        return {
            "type": "ir.actions.act_window",
            "name": "Att granska — %s" % self.name,
            "res_model": "document.law",
            "view_mode": "list,form",
            "domain": [
                ("ack_required_role_ids", "in", self.ack_role_ids.ids),
                ("id", "not in", read_law_ids),
            ],
            "context": {
                "default_ack_required_role_ids": [(6, 0, self.ack_role_ids.ids)],
            },
        }
