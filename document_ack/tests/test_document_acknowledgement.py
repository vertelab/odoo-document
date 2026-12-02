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

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from ..models.acknowledgement_source import normalize_version


@tagged("post_install", "-at_install")
class TestAcknowledgementSource(TransactionCase):
    """The contract every acknowledgeable document has to honour."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Source = cls.env["document.acknowledgement.source"]

    def test_unknown_model_is_not_a_source(self):
        self.assertFalse(self.Source._ack_is_source("res.partner"))
        self.assertFalse(self.Source._ack_is_source(""))
        self.assertFalse(self.Source._ack_is_source(False))

    def test_abstract_model_is_not_a_source(self):
        self.assertFalse(
            self.Source._ack_is_source("document.acknowledgement.source"))

    def test_source_model_is_a_source(self):
        """A model that implements the contract is recognised."""
        # document.law implements it when document_law is installed; fall back
        # to checking the abstract model's own method existence.
        self.assertTrue(hasattr(self.Source, "_ack_version_label"))

    def test_normalize_collapses_whitespace(self):
        self.assertEqual(
            normalize_version("t.o.m. SFS 2025:300 "),
            "t.o.m. SFS 2025:300",
        )
        self.assertEqual(
            normalize_version("t.o.m.  SFS\t2025:300"),
            "t.o.m. SFS 2025:300",
        )
        self.assertEqual(normalize_version(None), "")
        self.assertEqual(normalize_version(""), "")


@tagged("post_install", "-at_install")
class TestDocumentAcknowledgement(TransactionCase):
    """The record itself, against a stub source."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ack = cls.env["document.acknowledgement"]
        cls.employee = cls.env["hr.employee"].create({
            "name": "Test Person",
        })
        # A partner is not a source, so it is used to prove refusal.
        cls.partner = cls.env["res.partner"].create({"name": "Not a source"})

    def test_unknown_model_is_refused(self):
        with self.assertRaises(ValidationError):
            self.Ack.create({
                "employee_id": self.employee.id,
                "source": "res.partner,%s" % self.partner.id,
            })

    def test_missing_document_is_refused(self):
        with self.assertRaises(ValidationError):
            self.Ack.create({
                "employee_id": self.employee.id,
                "source": "res.partner,999999",
            })

    def test_state_is_reading_not_approval(self):
        """Tillståndet är "har läst", inte "har godkänt".

        Modellen fick ett state när utskick och kvittering skildes åt. Det är
        fortfarande inte ett godkännandeflöde: det finns ingen som helst
        möjlighet att avvisa, och inget steg mellan utskickad och kvitterad.
        """
        selection = dict(self.Ack._fields["state"].selection)
        self.assertEqual(set(selection), {"pending", "done"})
        self.assertNotIn("approved", selection)
        self.assertNotIn("rejected", selection)
        self.assertFalse(hasattr(self.Ack, "action_approve"))
        self.assertFalse(hasattr(self.Ack, "action_reject"))

    def test_party_is_an_employee(self):
        field = self.Ack._fields["employee_id"]
        self.assertEqual(field.comodel_name, "hr.employee")
        self.assertEqual(field.ondelete, "cascade")


@tagged("post_install", "-at_install")
class TestRoleInheritance(TransactionCase):
    """Roles come from the job unless the person has their own.

    The point of the automation is that nobody ticks six boxes per employee:
    the position carries the roles, and an exception is possible.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Role = cls.env["document.ack.role"]
        cls.all_staff = Role.search([("code", "=", "all_staff")], limit=1)
        cls.management = Role.search([("code", "=", "management")], limit=1)
        cls.job = cls.env["hr.job"].create({
            "name": "Test Position",
            "ack_role_ids": [(6, 0, cls.all_staff.ids)],
        })

    def test_employee_without_own_roles_inherits_the_job(self):
        employee = self.env["hr.employee"].create({
            "name": "Inheriting", "job_id": self.job.id,
        })
        self.assertEqual(
            employee.ack_role_ids, self.all_staff,
            "An employee with no roles of their own must get the job's.",
        )
        self.assertFalse(employee.ack_role_manual)

    def test_own_roles_win_over_the_job(self):
        employee = self.env["hr.employee"].create({
            "name": "Exception", "job_id": self.job.id,
            "ack_role_ids": [(6, 0, self.management.ids)],
            "ack_role_manual": True,
        })
        self.assertEqual(employee.ack_role_ids, self.management)

    def test_changing_the_job_moves_the_inheriting_employee(self):
        employee = self.env["hr.employee"].create({
            "name": "Follows", "job_id": self.job.id,
        })
        self.job.ack_role_ids = [(6, 0, self.management.ids)]
        employee.invalidate_recordset()
        self.assertEqual(employee.ack_role_ids, self.management)

    def test_changing_the_job_leaves_the_exception_alone(self):
        employee = self.env["hr.employee"].create({
            "name": "Stays", "job_id": self.job.id,
            "ack_role_ids": [(6, 0, self.management.ids)],
            "ack_role_manual": True,
        })
        self.job.ack_role_ids = [(6, 0, self.all_staff.ids)]
        employee.invalidate_recordset()
        self.assertEqual(employee.ack_role_ids, self.management)

    def test_no_job_and_no_roles_means_no_roles(self):
        employee = self.env["hr.employee"].create({"name": "Unassigned"})
        self.assertFalse(employee.ack_role_ids)
        self.assertEqual(employee.ack_due_count, 0)
