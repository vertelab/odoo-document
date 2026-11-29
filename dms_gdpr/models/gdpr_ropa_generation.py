# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Management Solution
#    Copyright (C) 2022- Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
##############################################################################
"""Filing a generated Article 30 register as a document.

The register is filed by hand, never on generation. ``_log_generation()`` runs
on every export, so filing automatically would create a document — and a
directory — every time somebody looked at the register.

The PDF is rendered from the report model's ``_render()`` values and the
report's QWeb template, not through ``_render_qweb_pdf``:
``report.gdpr_inventory.gdpr_ropa_report`` defines ``_render()`` but no
``_get_report_values()``, so the generic report action cannot render it. Using
``_render()`` keeps the filed document on the same rows as every other output
of the register.
"""

import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

ROPA_REPORT_TEMPLATE = "gdpr_inventory.gdpr_ropa_report"


class GdprRopaGeneration(models.Model):
    _name = "gdpr.ropa.generation"
    _inherit = "gdpr.ropa.generation"

    gdpr_inventory_id = fields.Many2one(
        comodel_name="gdpr.inventory",
        string="Filed In Inventory",
        copy=False,
        ondelete="set null",
        help="The processing activity whose directory the register is filed "
        "in. A register covers every active inventory; filing it under one "
        "records where the copy is kept.",
    )
    dms_file_id = fields.Many2one(
        comodel_name="dms.file",
        string="Filed Document",
        readonly=True,
        copy=False,
        ondelete="set null",
        help="The dms.file this register was filed as.",
    )

    def _get_register_filename(self):
        """Name of the filed register, distinct per generation."""
        self.ensure_one()
        stamp = (self.generated_at or fields.Datetime.now()).strftime(
            "%Y-%m-%d %H%M"
        )
        return _("Article 30 register %(stamp)s.pdf") % {"stamp": stamp}

    def _get_register_content(self):
        """The register as PDF bytes, from the same rows as the report."""
        self.ensure_one()
        values = self.env["report.gdpr_inventory.gdpr_ropa_report"]._render()
        html = self.env["ir.actions.report"]._render_template(
            ROPA_REPORT_TEMPLATE, values
        )
        # _render_template returns bytes in Odoo 18; _run_wkhtmltopdf expects
        # the bodies as text and calls body.encode() on each of them.
        if isinstance(html, bytes):
            html = html.decode()
        return self.env["ir.actions.report"]._run_wkhtmltopdf(
            [html], report_ref="gdpr_inventory.action_report_gdpr_ropa"
        )

    def action_file_register(self):
        """File this generation's register in an inventory's directory."""
        self.ensure_one()
        if self.dms_file_id:
            raise UserError(
                _(
                    "This generation is already filed as %(file)s.",
                    file=self.dms_file_id.display_name,
                )
            )
        if not self.gdpr_inventory_id:
            raise UserError(
                _(
                    "Choose the inventory to file the register under first. "
                    "A register covers every active inventory, so the copy has "
                    "to be tied to one of them."
                )
            )
        self.dms_file_id = self.gdpr_inventory_id._file_document(
            "register", self._get_register_content(), self._get_register_filename()
        )
        return self.dms_file_id
