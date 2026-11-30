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


class HrJob(models.Model):
    """The roles a position carries.

    This is where the automation starts: a job is a role in the business, and
    a person's job is already on the employee record. Putting the roles here
    means nobody has to tick six boxes per employee — they tick them once per
    position.
    """

    _inherit = "hr.job"

    ack_role_ids = fields.Many2many(
        "document.ack.role", string="Document roles",
        help="The staff groups this position belongs to. Employees in the "
             "position inherit them, unless they have their own.",
    )


class HrEmployee(models.Model):
    """Which acknowledgement groups this person belongs to."""

    _inherit = "hr.employee"

    ack_role_ids = fields.Many2many(
        "document.ack.role", string="Document roles",
        relation="hr_employee_document_ack_role_rel_own",
        column1="hr_employee_id", column2="document_ack_role_id",
        help="Roles set on the person directly. Left empty, the roles come "
             "from the job.",
    )
    ack_inherited_role_ids = fields.Many2many(
        "document.ack.role", string="Inherited from the job",
        compute="_compute_ack_inherited_role_ids",
        help="The roles the person's job carries. Read-only: change the job "
             "to change these.",
    )
    ack_effective_role_ids = fields.Many2many(
        "document.ack.role", string="Effective roles",
        compute="_compute_ack_effective_role_ids",
        help="What the coverage query uses: the person's own roles, plus the "
             "job's when the person has none of their own.",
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

    @api.depends("job_id.ack_role_ids")
    def _compute_ack_inherited_role_ids(self):
        for employee in self:
            employee.ack_inherited_role_ids = employee.job_id.ack_role_ids

    @api.depends("ack_role_ids", "job_id.ack_role_ids")
    def _compute_ack_effective_role_ids(self):
        """Own roles win over the job's.

        An employee who has been given roles explicitly keeps them even if the
        job says otherwise — the exception is the point of having both fields.
        An employee with none inherits the job's.
        """
        for employee in self:
            employee.ack_effective_role_ids = (
                employee.ack_role_ids or employee.job_id.ack_role_ids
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

    @api.depends("ack_role_ids", "job_id.ack_role_ids", "acknowledgement_ids")
    def _compute_ack_due_count(self):
        """Documents the person's roles require, that they have not read.

        The count is a convenience, not a rule: it looks for documents whose
        ack_required_role_ids intersect the person's roles and where no
        acknowledgement exists at all. Outdated ones are counted separately so
        the two lists stay distinguishable.
        """
        law_model = self.env["document.law"]
        for employee in self:
            roles = employee.ack_effective_role_ids
            if not roles:
                employee.ack_due_count = 0
                continue
            # Only acts assessed as relevant require an acknowledgement. An
            # act that passed through the feed but was judged not to concern
            # us must not appear as outstanding.
            laws = law_model.search([
                ("ack_required_role_ids", "in", roles.ids),
                ("assessment", "=", "relevant"),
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
        roles = self.ack_effective_role_ids
        if not roles:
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
                ("ack_required_role_ids", "in", roles.ids),
                ("assessment", "=", "relevant"),
                ("id", "not in", read_law_ids),
            ],
            "context": {
                "default_ack_required_role_ids": [(6, 0, roles.ids)],
            },
        }
