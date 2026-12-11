# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""dms.public.link.access — one row per request through a link.

WHY A SEPARATE MODEL AND NOT mail.message
=========================================
The log is queried by count and by date, not read as a conversation. A
``mail.message`` row per anonymous download would put noise in every
follower's chatter and would make "how many downloads" a message search.

``resource_id`` IS DELIBERATELY NOT A FOREIGN KEY
=================================================
It is a plain integer, because the log must survive the file: a download that
happened is a fact whether or not the document still exists. Turning it into a
Many2one would cascade the row away with the file and destroy the audit trail
exactly when it matters most. A row whose resource is gone is a valid row — it
says "this was downloaded, and the file has since been removed".

The same applies to ``link_id``: ``ondelete='set null'``, not cascade.
"""

import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class DmsPublicLinkAccess(models.Model):
    _name = "dms.public.link.access"
    _description = "DMS Public Link Access"
    _order = "access_date desc, id desc"

    link_id = fields.Many2one(
        "dms.public.link",
        string="Link",
        ondelete="set null",
        index=True,
        help="Set to null when the link is deleted. The record stays: a "
             "download that happened is a fact regardless.",
    )
    link_label = fields.Char(
        string="Link Label",
        help="A copy of the link's label, so a log row is readable after the "
             "link itself is gone.",
    )
    resource_model = fields.Char(string="Resource Type")
    resource_id = fields.Integer(
        string="Resource ID",
        index=True,
        help="Not a foreign key, deliberately. See the module docstring.",
    )
    resource_name = fields.Char(string="Resource")
    outcome = fields.Selection(
        [
            ("ok", "Served"),
            ("bad_password", "Wrong password"),
            ("expired", "Expired"),
            ("revoked", "Revoked"),
            ("not_found", "Not found"),
            ("rate_limited", "Rate limited"),
            ("too_large", "Too large"),
            ("forbidden_type", "Forbidden type"),
        ],
        string="Outcome",
        required=True,
        index=True,
    )
    access_date = fields.Datetime(
        string="When",
        default=fields.Datetime.now,
        required=True,
        index=True,
    )
    source_address = fields.Char(
        string="Source Address",
        help="The client address as Odoo saw it. Behind a reverse proxy this "
             "is whatever X-Forwarded-For was resolved to — check the proxy "
             "configuration if it always looks the same.",
    )
    user_agent = fields.Char(string="User Agent")
