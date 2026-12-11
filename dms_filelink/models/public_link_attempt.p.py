# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""dms.public.link.attempt — the rate-limit counter.

WHY A TABLE AND NOT MEMORY
==========================
Odoo runs several workers. A per-process counter would let an attacker
multiply the budget by the worker count, which is the whole thing the limiter
exists to prevent. There is no redis or memcached in the stack, so the
database is the only place a counter can be shared.

ONE ROW PER (token, address) PER WINDOW
=======================================
Updated in place with ``attempts = attempts + 1``, not one row per request.
A burst from one address updates one row repeatedly; a distributed burst is
bounded by the number of distinct addresses, which is exactly what the
limiter is meant to detect. Rows are pruned by the same cron that expires
links.

ONLY FAILED ATTEMPTS ARE COUNTED
================================
A successful download is not a guess and must not consume the budget — a
shared link with a cap of 100 would otherwise lock out its own recipients
after ten downloads.

``token_hash`` IS NOT A FOREIGN KEY
===================================
An attempt against a token that never existed has no link to point at, and
that is precisely the traffic the limiter must count.
"""

import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class DmsPublicLinkAttempt(models.Model):
    _name = "dms.public.link.attempt"
    _description = "DMS Public Link Attempt"
    _order = "window_start desc, id desc"

    token_hash = fields.Char(
        string="Token Hash",
        required=True,
        index=True,
        help="The sha256 of the token that was tried. Never the token: a "
             "rate-limit row must not be a credential store.",
    )
    source_address = fields.Char(
        string="Source Address",
        required=True,
        index=True,
        default="",
        help="Empty string rather than NULL, so the unique constraint works "
             "on addresses Odoo could not resolve.",
    )
    attempts = fields.Integer(
        string="Attempts",
        default=0,
        required=True,
    )
    window_start = fields.Datetime(
        string="Window Start",
        default=fields.Datetime.now,
        required=True,
        index=True,
    )

    _sql_constraints = [
        (
            "token_address_window_uniq",
            "unique(token_hash, source_address, window_start)",
            "One attempt row per token, address and window.",
        ),
    ]
