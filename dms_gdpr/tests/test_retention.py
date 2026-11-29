# -*- coding: utf-8 -*-
"""Retention: the dry run reports the inventory's documents.

The legal hold itself is owned by ``gdpr-legal-hold`` in ``odoo-gdpr`` and
lives on ``gdpr.object``. These tests only assert what the bridge does with it:
read it, and never let a held document stop the run.
"""

import base64

from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.base.tests.common import BaseCommon


@tagged("post_install", "-at_install")
class TestDmsGdprRetention(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.erasure = cls.env.ref("gdpr_inventory.restrict_method_erase")
        cls.partner = cls.env["res.partner"].create({"name": "Data subject"})
        cls.inventory = cls.env["gdpr.inventory"].create(
            {
                "name": "Customer records",
                "category": cls.env["gdpr.category"]
                .create({"name": "Customers"})
                .id,
                "user_id": cls.env.user.id,
                "lawsection_id": cls.env.ref(
                    "gdpr_inventory.lawfullness_consent"
                ).id,
                "purpose_limitation": "Keep the customer relationship.",
                "company_id": cls.env.company.id,
                "data_local": True,
                "inventory_model": cls.env["ir.model"]._get("res.partner").id,
                "restrict_domain": "[('id', '=', %d)]" % cls.partner.id,
                "restrict_method_id": cls.erasure.id,
                "dry_run": True,
            }
        )
        cls.env["gdpr.object"].create(
            {
                "gdpr_id": cls.inventory.id,
                "object_model": "res.partner",
                "object_res_id": cls.partner.id,
                "partner_id": cls.partner.id,
            }
        )
        cls.document = cls.inventory._file_document(
            "pub", b"%PDF-1.4 dpa", "dpa.pdf"
        )

    def _make_officer(self):
        """The retention run is officer-only; the test user is not one."""
        self.env.user.groups_id |= self.env.ref("gdpr_inventory.group_gdpr_officer")

    def test_documents_are_part_of_the_inventory(self):
        self.assertIn(self.document, self.inventory._get_retention_documents())

    def test_dry_run_reports_the_documents(self):
        self._make_officer()
        summary = self.inventory.restrict_objects()
        self.assertIn(self.document, summary["documents"])
        self.assertFalse(summary["documents_held"])
        self.assertFalse(summary["restricted"])
        self.assertFalse(self.document.exists() is False)

    def test_held_document_is_reported_and_skipped(self):
        self._make_officer()
        gdpr_object = self.inventory.object_ids
        gdpr_object.action_set_hold("Ongoing dispute")
        summary = self.inventory.restrict_objects()
        self.assertIn(self.document, summary["documents_held"])
        self.assertFalse(summary["restricted"])
        self.assertTrue(self.document.exists())

    def test_a_held_document_does_not_stop_the_run(self):
        """One held record must not hide the rest of the batch."""
        self._make_officer()
        second_partner = self.env["res.partner"].create({"name": "Second subject"})
        self.env["gdpr.object"].create(
            {
                "gdpr_id": self.inventory.id,
                "object_model": "res.partner",
                "object_res_id": second_partner.id,
                "partner_id": second_partner.id,
            }
        )
        self.inventory.restrict_domain = "[('id', 'in', [%d, %d])]" % (
            self.partner.id,
            second_partner.id,
        )
        second_document = self.inventory._file_document(
            "policy", b"%PDF-1.4 policy", "policy.pdf"
        )
        # A document that describes ONE data subject is filed against that
        # record, not against the inventory: _file_document() links to the
        # inventory, which cannot tell two subjects apart. This is the case
        # the test is about — the held record's own document.
        held_document = self.inventory._file_document(
            "pub", b"%PDF-1.4 dpa", "dpa-held.pdf", record=self.partner)
        self.inventory.object_ids.filtered(
            lambda gdpr_object: gdpr_object.object_res_id == self.partner.id
        ).action_set_hold("Ongoing dispute")

        summary = self.inventory.restrict_objects()

        self.assertIn(held_document, summary["documents_held"])
        self.assertNotIn(held_document, summary["documents"])
        # The inventory-level document and the other subject's stay in the run.
        self.assertIn(second_document, summary["documents"])

    def test_hold_is_refused_for_a_non_officer(self):
        """The hold is not the bridge's to set — it is the officer's."""
        non_officer = (
            self.env["res.users"]
            .create(
                {
                    "name": "Non officer",
                    "login": "non.officer@example.com",
                    "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
                }
            )
        )
        with self.assertRaises(AccessError):
            self.inventory.object_ids.with_user(non_officer).action_set_hold(
                "Not allowed"
            )
