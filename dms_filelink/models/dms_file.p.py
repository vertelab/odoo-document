# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""dms.file — the links that point at this file, and the button to make one."""

import logging

from odoo import _, fields, models

_logger = logging.getLogger(__name__)


class DmsFile(models.Model):
    _inherit = "dms.file"

    public_link_ids = fields.One2many(
        "dms.public.link",
        "resource_id",
        string="Links",
        domain=[("resource_model", "=", "dms.file")],
    )
    public_link_count = fields.Integer(
        string="Public Links",
        compute="_compute_public_link_count",
    )
    public_link_access_ids = fields.One2many(
        "dms.public.link.access",
        "resource_id",
        string="Public Link Accesses",
        domain=[("resource_model", "=", "dms.file")],
    )

    def _compute_public_link_count(self):
        for record in self:
            record.public_link_count = self.env["dms.public.link"].search_count([
                ("resource_model", "=", "dms.file"),
                ("resource_id", "=", record.id),
            ])

    def action_create_public_link(self):
        """Open the create-link form for this file."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Public Link"),
            "res_model": "dms.public.link",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_resource_model": "dms.file",
                "default_resource_id": self.id,
                "default_name": self.name,
            },
        }

    def action_view_public_links(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Public Links"),
            "res_model": "dms.public.link",
            "view_mode": "list,form",
            "domain": [
                ("resource_model", "=", "dms.file"),
                ("resource_id", "=", self.id),
            ],
            "context": {"default_resource_model": "dms.file",
                        "default_resource_id": self.id},
        }

    def action_view_public_link_access(self):
        """The access log for this file — the answer to "who saw this"."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Public Link Access"),
            "res_model": "dms.public.link.access",
            "view_mode": "list,form",
            "domain": [
                ("resource_model", "=", "dms.file"),
                ("resource_id", "=", self.id),
            ],
        }

    def _get_binary_max_size(self):
        """The one size cap, from the Filelink settings.

        ``dms`` reads ``dms.binary_max_size`` (default 25 MB). This module
        owns the number instead, so the form, WebDAV, SFTP, the mobile
        capture and the Filelink upload all refuse at the same point with
        the same message.
        """
        return int(
            self.env["ir.config_parameter"].sudo().get_param(
                "dms_filelink.max_size_mb", default=1024
            )
        )
