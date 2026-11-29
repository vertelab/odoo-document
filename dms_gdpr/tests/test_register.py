# -*- coding: utf-8 -*-
"""Filing the generated Article 30 register as a document."""

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.base.tests.common import BaseCommon


@tagged("post_install", "-at_install")
class TestDmsGdprRegister(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inventory = cls.env["gdpr.inventory"].create(
            {
                "name": "Marketing processing",
                "category": cls.env["gdpr.category"]
                .create({"name": "Marketing"})
                .id,
                "user_id": cls.env.user.id,
                "lawsection_id": cls.env.ref(
                    "gdpr_inventory.lawfullness_consent"
                ).id,
                "purpose_limitation": "Send the newsletter the customer asked for.",
                "company_id": cls.env.company.id,
            }
        )
        cls.generation = cls.env["gdpr.ropa.generation"].create(
            {
                "user_id": cls.env.user.id,
                "inventory_count": 1,
                "gdpr_inventory_id": cls.inventory.id,
            }
        )

    def test_register_is_filed_in_the_inventory_directory(self):
        dms_file = self.generation.action_file_register()
        self.assertEqual(dms_file.directory_id, self.inventory.dms_directory_id)
        self.assertEqual(dms_file.res_model, "gdpr.inventory")
        self.assertEqual(dms_file.res_id, self.inventory.id)
        self.assertEqual(self.generation.dms_file_id, dms_file)

    def test_filed_register_is_tagged(self):
        dms_file = self.generation.action_file_register()
        self.assertEqual(
            dms_file.tag_ids, self.env.ref("dms_gdpr.dms_tag_gdpr_register")
        )

    def test_generation_and_document_point_at_each_other(self):
        dms_file = self.generation.action_file_register()
        self.assertEqual(self.generation.dms_file_id, dms_file)
        self.assertEqual(dms_file.res_id, self.generation.gdpr_inventory_id.id)

    def test_filing_twice_is_refused(self):
        """A second click must not file a duplicate."""
        self.generation.action_file_register()
        with self.assertRaises(UserError):
            self.generation.action_file_register()
        self.assertEqual(self.inventory.doc_count, 1)

    def test_filing_without_an_inventory_is_refused(self):
        generation = self.env["gdpr.ropa.generation"].create(
            {"user_id": self.env.user.id, "inventory_count": 1}
        )
        with self.assertRaises(UserError):
            generation.action_file_register()
