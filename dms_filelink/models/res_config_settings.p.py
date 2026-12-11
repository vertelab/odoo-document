# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""res.config.settings — the Filelink limits.

ONE SIZE SETTING, NOT TWO
=========================
Caddy has no default request-body limit: ``request_body``'s ``max_size`` is
an int64 with ``omitempty``, and when it is zero the middleware wraps
nothing. There is no "Caddy default" to stay under, so a second field for the
proxy would hold a number the administrator invented.

The case a second field would guard is also not the dangerous one. A proxy
below this limit gives the user an empty 413 — annoying, but nothing is
stored. A proxy above it is harmless: Odoo refuses with a clear message.

ONE NUMBER, ONE ENFORCEMENT POINT
=================================
``dms.file._get_binary_max_size()`` is overridden to return this setting, so
``dms``'s own size constraint uses the same number and the same message. A
cap that applies to Filelink but not to the form would be two caps.
"""

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    dms_filelink_max_size_mb = fields.Integer(
        string="Maximum Upload Size (MB)",
        config_parameter="dms_filelink.max_size_mb",
        default=1024,
        help="Applies to every upload in the document system, not only to "
             "Filelink: a size cap that applies to one path and not another "
             "is two caps.\n\n"
             "1 GB by default, so a fresh install works without touching the "
             "reverse proxy. If the proxy caps lower, the user sees a 413 "
             "before Odoo is reached — lower this setting to match, or raise "
             "the proxy's request_body max_size.",
    )
    dms_filelink_max_days = fields.Integer(
        string="Maximum Link Lifetime (days)",
        config_parameter="dms_filelink.max_days",
        default=30,
        help="The longest a Filelink link may live. The add-on offers the "
             "default below and lets the user lower it, never raise it.",
    )
    dms_filelink_default_days = fields.Integer(
        string="Default Link Lifetime (days)",
        config_parameter="dms_filelink.default_days",
        default=7,
    )
    dms_filelink_max_downloads = fields.Integer(
        string="Maximum Downloads",
        config_parameter="dms_filelink.max_downloads",
        default=100,
        help="0 = unlimited.",
    )
    dms_filelink_default_downloads = fields.Integer(
        string="Default Downloads",
        config_parameter="dms_filelink.default_downloads",
        default=10,
    )
