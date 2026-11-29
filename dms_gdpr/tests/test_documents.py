# -*- coding: utf-8 -*-
"""Filing documents against an inventory, and finding them again."""

import base64

from odoo.tests import tagged

from odoo.addons.base.tests.common import BaseCommon


@tagged("post_install", "-at_install")
class TestDmsGdprDocuments(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inventory = cls.env["gdpr.inventory"].create(
            {
                "name": "Payroll processing",
                "category": cls.env["gdpr.category"].create({"name": "Employees"}).id,
                "user_id": cls.env.user.id,
                "lawsection_id": cls.env.ref(
                    "gdpr_inventory.lawfullness_obligation"
                ).id,
                "purpose_id": cls.env.ref("gdpr_inventory.lawfullness_obligation").id,
                "purpose_limitation": "Pay salaries as required by law.",
                "company_id": cls.env.company.id,
            }
        )

    def _file(self, kind="pub", name="dpa.pdf"):
        return self.inventory._file_document(kind, b"%PDF-1.4 test", name)

    def test_file_document_lands_in_the_inventory_directory(self):
        file_ = self._file()
        self.assertEqual(file_.directory_id, self.inventory.dms_directory_id)
        self.assertEqual(file_.res_model, "gdpr.inventory")
        self.assertEqual(file_.res_id, self.inventory.id)
        self.assertEqual(base64.b64decode(file_.content), b"%PDF-1.4 test")

    def test_file_document_carries_its_document_type(self):
        file_ = self._file("dpia", "dpia.pdf")
        self.assertEqual(
            file_.tag_ids, self.env.ref("dms_gdpr.dms_tag_gdpr_dpia")
        )

    def test_every_document_type_has_a_tag(self):
        """The four types are declared in data/; none may fall back to nothing."""
        for kind in ("pub", "dpia", "policy", "register"):
            with self.subTest(kind=kind):
                self.assertTrue(self.inventory._get_document_tag(kind))

    def test_unknown_document_type_is_refused(self):
        with self.assertRaises(ValueError):
            self.inventory._file_document("contract", b"x", "x.txt")

    def test_documents_are_findable_by_inventory(self):
        file_ = self._file()
        found = self.env["dms.file"].search(
            [("res_model", "=", "gdpr.inventory"), ("res_id", "=", self.inventory.id)]
        )
        self.assertIn(file_, found)
        self.assertEqual(self.inventory.doc_count, 1)

    def test_documents_are_findable_by_purpose(self):
        """The purpose is the inventory's; the file reaches it through res_id."""
        file_ = self._file()
        by_purpose = self.env["gdpr.inventory"].search(
            [("purpose_id", "=", self.inventory.purpose_id.id)]
        )
        self.assertIn(self.inventory, by_purpose)
        self.assertIn(
            file_,
            self.env["dms.file"].search(
                [("res_id", "in", by_purpose.ids), ("res_model", "=", "gdpr.inventory")]
            ),
        )

    def test_documents_are_findable_by_document_type(self):
        file_ = self._file("policy", "policy.pdf")
        self._file("dpia", "dpia.pdf")
        found = self.env["dms.file"].search(
            [("tag_ids", "in", self.env.ref("dms_gdpr.dms_tag_gdpr_policy").ids)]
        )
        self.assertEqual(found, file_)

    def test_directory_has_no_access_group(self):
        """inherit mode: access is the inventory's ir.rule, not a group here."""
        self.assertFalse(self.inventory.dms_directory_id.group_ids)
