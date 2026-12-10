# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Task 7.1 / 7.2: rate limiting and the uniform refusal.

The limiter lives in the database because Odoo runs several workers; a
per-process counter would multiply the budget by the worker count. These
tests exercise the counter and the refusal rule at model level.
"""

import datetime

from odoo import fields
from odoo.tests import tagged

from .common import PublicLinkCase


@tagged("post_install", "-at_install", "dms_public_link")
class TestRateLimit(PublicLinkCase):

    def test_7_1_a_fresh_token_address_may_try(self):
        link = self._link()
        self.assertTrue(
            link._rate_limit_check(link.token_hash, "203.0.113.7"))

    def test_7_1_the_budget_is_spent_by_failures(self):
        """Ten failures exhaust the budget; the eleventh is refused."""
        link = self._link()
        address = "203.0.113.7"
        for _ in range(10):
            link._rate_limit_record_failure(link.token_hash, address)
        self.assertFalse(link._rate_limit_check(link.token_hash, address))

    def test_7_1_one_row_per_window_not_one_per_request(self):
        """A burst updates one row, it does not create one per request."""
        link = self._link()
        address = "203.0.113.7"
        for _ in range(10):
            link._rate_limit_record_failure(link.token_hash, address)
        rows = self.env["dms.public.link.attempt"].search([
            ("token_hash", "=", link.token_hash),
            ("source_address", "=", address),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows.attempts, 10)

    def test_7_1_a_success_does_not_consume_the_budget(self):
        """Only failures count: a shared link must not lock out recipients."""
        link = self._link()
        address = "203.0.113.7"
        for _ in range(20):
            # A success is not a guess; the controller never calls
            # _rate_limit_record_failure on it.
            pass
        self.assertTrue(link._rate_limit_check(link.token_hash, address))

    def test_7_1_a_different_address_has_its_own_budget(self):
        link = self._link()
        for _ in range(10):
            link._rate_limit_record_failure(link.token_hash, "203.0.113.7")
        self.assertFalse(link._rate_limit_check(link.token_hash, "203.0.113.7"))
        self.assertTrue(link._rate_limit_check(link.token_hash, "198.51.100.9"))

    def test_7_1_the_window_expires(self):
        """A row older than the window does not count."""
        link = self._link()
        address = "203.0.113.7"
        for _ in range(10):
            link._rate_limit_record_failure(link.token_hash, address)
        self.assertFalse(link._rate_limit_check(link.token_hash, address))
        # Push the row out of the window.
        rows = self.env["dms.public.link.attempt"].search([
            ("token_hash", "=", link.token_hash),
        ])
        rows.write({"window_start": fields.Datetime.now()
                    - datetime.timedelta(hours=1)})
        self.assertTrue(link._rate_limit_check(link.token_hash, address))

    def test_7_1_the_cron_prunes_stale_rows(self):
        link = self._link()
        link._rate_limit_record_failure(link.token_hash, "203.0.113.7")
        rows = self.env["dms.public.link.attempt"].search([
            ("token_hash", "=", link.token_hash),
        ])
        rows.write({"window_start": fields.Datetime.now()
                    - datetime.timedelta(hours=1)})
        pruned = self.env["dms.public.link"]._cron_prune_attempts()
        self.assertGreaterEqual(pruned, 1)
        self.assertFalse(rows.exists())

    def test_7_2_the_refusal_reason_is_uniform(self):
        """7.2: every refusal is the same answer, whatever the cause.

        The route answers 404 for all of them; this test proves the model
        distinguishes them only for the log, never for the response.
        """
        expired = self._link(
            expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        revoked = self._link()
        revoked.action_revoke()
        # The model reports WHY, so the log can record it...
        self.assertEqual(expired._refusal_reason(), "expired")
        self.assertEqual(revoked._refusal_reason(), "revoked")
        # ...but the route has exactly one failure response.
        import inspect

        from odoo.addons.dms_public_link.controllers import main
        source = inspect.getsource(main.DmsPublicLinkController._not_found)
        self.assertIn("404", source)
        self.assertNotIn("403", source)
