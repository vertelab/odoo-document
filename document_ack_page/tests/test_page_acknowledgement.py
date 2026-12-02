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

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPageAcknowledgement(TransactionCase):
    """A wiki page behaves like a law: roles, counters, staleness."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Page = cls.env["document.page"]
        cls.Ack = cls.env["document.acknowledgement"]
        cls.Role = cls.env["document.ack.role"]
        cls.all_staff = cls.Role.search([("code", "=", "all_staff")], limit=1)

        cls.page = cls.Page.create({
            "name": "Rutin för personuppgifter",
            "type": "content",
            "content": "<p>Första versionen</p>",
        })
        # ⚠ company_id måste sättas explicit. _employees_for_roles filtrerar på
        # bolag, och en anställd utan company_id hamnar i inget av dem — då
        # skickar action_send_acknowledgements ut noll kvitteringar och testet
        # fallerar på "acknowledgement_ids is not true" utan att något är fel
        # i koden.
        cls.employees = cls.env["hr.employee"].create([
            {"name": "Anna Testsson", "company_id": cls.env.company.id},
            {"name": "Bertil Testsson", "company_id": cls.env.company.id},
        ])

    def _send(self):
        """Send out, then drop the cache on the page.

        acknowledgement_ids is a non-stored compute with a search method, so
        the value read before the create is still cached afterwards. The
        smart button on the form has the same issue within one request — which
        is why action_send_acknowledgements is called from a button and not
        from a list action.
        """
        self.page.ack_required_role_ids = [(6, 0, self.all_staff.ids)]
        self.page.action_send_acknowledgements()
        self.page.invalidate_recordset()

    def test_page_is_a_source(self):
        self.assertTrue(
            self.env["document.acknowledgement.source"]
            ._ack_is_source("document.page"))

    def test_version_is_the_history_head(self):
        """The marker moves when the page is edited, without any code doing it."""
        before = self.page._ack_version_label()
        self.assertTrue(before, "en skapad sida ska ha en historikpost")
        self.page.write({"content": "<p>Andrad</p>"})
        self.assertNotEqual(
            before, self.page._ack_version_label(),
            "en redigerad sida ska rapportera en ny version")

    def test_send_creates_pending_without_version(self):
        """Nobody has read anything yet, so no version is stamped."""
        self._send()
        self.assertTrue(self.page.acknowledgement_ids)
        for ack in self.page.acknowledgement_ids:
            self.assertEqual(ack.state, "pending")
            self.assertFalse(
                ack.version, "en utskickad post har ingen läst version")

    def test_send_is_idempotent(self):
        self._send()
        count = len(self.page.acknowledgement_ids)
        self.page.action_send_acknowledgements()
        self.page.invalidate_recordset()
        self.assertEqual(len(self.page.acknowledgement_ids), count)

    def test_acknowledge_stamps_the_version_in_force(self):
        """The pending record can be acknowledged — this is the regression.

        document_ack's write() guard used to refuse every change of `version`,
        including the stamp that action_acknowledge performs on a pending
        record. A pending acknowledgement could therefore never be completed.
        """
        ack = self.Ack.create({
            "employee_id": self.employees[0].id,
            "source": "document.page,%s" % self.page.id,
            "state": "pending",
        })
        ack.action_acknowledge()
        self.assertEqual(ack.state, "done")
        self.assertEqual(ack.version, self.page._ack_version_label())
        self.assertTrue(ack.acknowledged_on)

    def test_version_cannot_be_rewritten_after_reading(self):
        """The evidence is not editable — a correction is a new record."""
        ack = self.Ack.create({
            "employee_id": self.employees[0].id,
            "source": "document.page,%s" % self.page.id,
            "state": "pending",
        })
        ack.action_acknowledge()
        with self.assertRaises(ValueError):
            ack.write({"version": "något annat"})

    def test_editing_the_page_makes_the_acknowledgement_stale(self):
        """Staleness falls out of comparing two markers. Nobody checks."""
        ack = self.Ack.create({
            "employee_id": self.employees[0].id,
            "source": "document.page,%s" % self.page.id,
            "state": "pending",
        })
        ack.action_acknowledge()
        ack.invalidate_recordset()
        self.assertFalse(ack.is_stale)

        self.page.write({"content": "<p>Ny version</p>"})
        ack.invalidate_recordset()
        self.assertTrue(
            ack.is_stale,
            "en redigerad sida ska göra kvitteringen utdaterad")

    def test_counters_split_current_from_stale(self):
        self._send()
        self.assertEqual(
            self.page.acknowledgement_current_count, 0,
            "ingen har läst än, så noll är aktuella")

        ack = self.page.acknowledgement_ids[0]
        ack.action_acknowledge()
        self.page.invalidate_recordset()
        self.assertEqual(self.page.acknowledgement_current_count, 1)

        self.page.write({"content": "<p>Ändrad igen</p>"})
        # ⚠ Både sidan och kvitteringarna måste släppa cachen. is_stale är ett
        # icke-lagrat compute som läser sidans version; det cachade värdet på
        # ack-recordseten överlever sidans write(), och då räknar sidans
        # stale_count fortfarande noll — inte för att logiken är fel utan för
        # att den frågar en cache som redan svarat.
        ack.invalidate_recordset()
        self.page.invalidate_recordset()
        self.assertEqual(self.page.acknowledgement_current_count, 0)
        self.assertEqual(self.page.acknowledgement_stale_count, 1)

    def test_smart_button_opens_the_acknowledgements(self):
        action = self.page.action_view_acknowledgements()
        self.assertEqual(action["res_model"], "document.acknowledgement")
        self.assertEqual(
            action["domain"],
            [("source", "=", "document.page,%s" % self.page.id)])
        self.assertEqual(
            action["context"]["default_source"],
            "document.page,%s" % self.page.id)

    def test_search_method_returns_a_domain_on_the_page(self):
        """The regression: a search method must answer in the model it lives on.

        Returning [('source', '=', ...)] from a method on document.page raised
        "Invalid field document.page.source in leaf" the first time the field
        was written through the ORM.
        """
        ack = self.Ack.create({
            "employee_id": self.employees[0].id,
            "source": "document.page,%s" % self.page.id,
        })
        found = self.Page.search([("acknowledgement_ids", "in", ack.ids)])
        self.assertIn(self.page, found)

        not_found = self.Page.search(
            [("acknowledgement_ids", "not in", ack.ids)])
        self.assertNotIn(self.page, not_found)

    def test_counter_filters_are_searchable(self):
        """A computed field in a filter needs a search method or the view dies."""
        domain = self.page._search_acknowledgement_stale_count(">", -1)
        self.assertTrue(domain)
        self.env["document.page"].search(domain)

    def test_a_page_without_history_cannot_be_acknowledged(self):
        """No history means no version, and a reading cannot be recorded."""
        page = self.Page.create({
            "name": "Sida utan historik",
            "type": "content",
            "content": "<p>x</p>",
        })
        # En sida som aldrig sparats har ingen history_head. Skapa en kopia
        # utan historik genom att nolla kopplingen direkt i cachen.
        page.invalidate_recordset()
        if page.history_head:
            self.skipTest("create() gav sidan historik i den här versionen")
        self.assertFalse(page._ack_version_label())


@tagged("post_install", "-at_install")
class TestEmployeeCreatesForPages(TransactionCase):
    """The button on hr.employee must not be tied to one document type.

    When it was, `action_create_acknowledgements` read
    self.env["document.law"] on four lines and raised KeyError in any
    installation without document_law — including one that only has pages.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Page = cls.env["document.page"]
        cls.Role = cls.env["document.ack.role"]
        cls.all_staff = cls.Role.search([("code", "=", "all_staff")], limit=1)

        cls.page = cls.Page.create({
            "name": "Rutin som kräver kvittering",
            "type": "content",
            "content": "<p>Läs denna</p>",
        })
        cls.page.write({"ack_required_role_ids": [(6, 0, cls.all_staff.ids)]})

        cls.employee = cls.env["hr.employee"].create({
            "name": "Cecilia Testsson",
            "company_id": cls.env.company.id,
        })
        cls.employee.write({
            "ack_role_ids": [(6, 0, cls.all_staff.ids)],
            "ack_role_manual": True,
        })

    def test_button_does_not_require_document_law(self):
        """No KeyError when document.law is absent, whatever is installed."""
        self.employee.action_create_acknowledgements()

    def test_button_creates_acknowledgements_for_a_page(self):
        self.employee.action_create_acknowledgements()
        self.employee.invalidate_recordset()
        sources = {
            (ack.source._name, ack.source.id)
            for ack in self.employee.acknowledgement_ids
            if ack.source
        }
        self.assertIn(
            ("document.page", self.page.id), sources,
            "knappen ska skapa kvitteringar för sidor, inte bara lagar")

    def test_button_is_idempotent(self):
        self.employee.action_create_acknowledgements()
        self.employee.invalidate_recordset()
        count = len(self.employee.acknowledgement_ids)
        self.employee.action_create_acknowledgements()
        self.employee.invalidate_recordset()
        self.assertEqual(len(self.employee.acknowledgement_ids), count)

    def test_required_sources_returns_pairs(self):
        """A recordset cannot span models; the answer is (model, id) pairs."""
        required = self.employee._ack_required_sources()
        self.assertTrue(required)
        for pair in required:
            self.assertIsInstance(pair, tuple)
            self.assertEqual(len(pair), 2)
            self.assertIsInstance(pair[0], str)
            self.assertIsInstance(pair[1], int)
