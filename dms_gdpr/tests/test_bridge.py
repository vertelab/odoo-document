# -*- coding: utf-8 -*-
from odoo.tests import tagged

from odoo.addons.dms_record.tests.bridge_case import DmsBridgeCase


@tagged("post_install", "-at_install")
class TestDmsGdprInventory(DmsBridgeCase):
    model = "gdpr.inventory"
    access_mode = "inherit"
    storage_xmlid = "dms_gdpr.gdpr_inventory_dms_storage"

    def _create_record_vals(self):
        return {
            "name": "Test processing activity",
            "category": self.env["gdpr.category"]
            .create({"name": "Test category"})
            .id,
            "user_id": self.env.user.id,
            "lawsection_id": self.env.ref("gdpr_inventory.lawfullness_contract").id,
            "purpose_limitation": "Deliver the service the customer asked for.",
            "company_id": self.env.company.id,
        }

    def _create_record(self):
        return self.env["gdpr.inventory"].create(self._create_record_vals())
