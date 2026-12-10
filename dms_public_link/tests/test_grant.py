# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Tasks 2.x, 3.x, 5.x, 5b.x, 6.x: the routes, the grant, the log.

These are model-level tests: they exercise ``_find_by_token``,
``_refusal_reason``, ``_check_password``, ``_consume_download`` and the log,
which is where the behaviour lives. The HTTP layer is a thin translation of
those calls, and a browser test of it belongs in the manual test document.
"""

import datetime

from odoo import fields
from odoo.tests import tagged

from .common import PublicLinkCase


@tagged("post_install", "-at_install", "dms_public_link")
class TestGrant(PublicLinkCase):

    # ── 2.2 / 5.1: refusal ─────────────────────────────────────────────

    def test_2_2_unknown_token_does_not_resolve(self):
        self.assertFalse(
            self.env["dms.public.link"]._find_by_token("nope"))

    def test_2_2_expired_and_revoked_refuse_with_the_same_reason_shape(self):
        """2.2: expired and revoked both refuse; both are 404 at the route."""
        expired = self._link(expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        revoked = self._link()
        revoked.action_revoke()
        self.assertEqual(expired._refusal_reason(), "expired")
        self.assertEqual(revoked._refusal_reason(), "revoked")
        self.assertFalse(expired._is_usable())
        self.assertFalse(revoked._is_usable())

    def test_5_1_revocation_is_immediate(self):
        """5.1: the next read of the row sees revoked_at."""
        link = self._link()
        self.assertTrue(link._is_usable())
        link.action_revoke()
        self.assertFalse(link._is_usable())
        self.assertEqual(link.state, "revoked")

    def test_5_2_revocation_needs_no_cache_flush(self):
        """5.2: a fresh lookup after revocation refuses."""
        link = self._link()
        token = self._token_of(link)
        link.action_revoke()
        found = self.env["dms.public.link"]._find_by_token(token)
        self.assertFalse(found._is_usable())

    # ── 3.x: password ──────────────────────────────────────────────────

    def test_3_1_a_password_link_requires_the_password(self):
        link = self._link(password="hemligt")
        self.assertTrue(link.password_hash)
        self.assertFalse(link._check_password("fel"))
        self.assertTrue(link._check_password("hemligt"))

    def test_3_2_the_clear_password_is_never_stored(self):
        """3.2: only the hash is in the row."""
        link = self._link(password="hemligt")
        self.assertNotIn("hemligt", str(link.read()[0]))
        self.assertIn("pbkdf2", link.password_hash)

    def test_3_3_changing_the_password_changes_the_hash(self):
        """3.3: a new password is a new hash, so an old session's proof fails."""
        link = self._link(password="forsta")
        first_hash = link.password_hash
        link.write({"password": "andra"})
        self.assertNotEqual(link.password_hash, first_hash)
        self.assertFalse(link._check_password("forsta"))
        self.assertTrue(link._check_password("andra"))

    def test_3_3_removing_the_password_clears_the_hash(self):
        link = self._link(password="forsta")
        link.write({"password": False})
        self.assertFalse(link.password_hash)
        self.assertTrue(link._check_password(""))

    # ── 3.4 / 5b.4: expiry ─────────────────────────────────────────────

    def test_3_4_expiry_is_checked_at_request_time(self):
        link = self._link(
            expires_at=fields.Datetime.now() + datetime.timedelta(hours=1))
        self.assertTrue(link._is_usable())
        link.expires_at = fields.Datetime.now() - datetime.timedelta(seconds=1)
        self.assertFalse(link._is_usable())

    def test_5b_4_the_cron_expires_links(self):
        link = self._link(
            expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        count = self.env["dms.public.link"]._cron_expire_links()
        self.assertGreaterEqual(count, 1)
        self.assertTrue(link.revoked_at)

    # ── 5b.1–5b.3: the cap ─────────────────────────────────────────────

    def test_5b_1_the_cap_refuses_the_second_download(self):
        link = self._link(max_downloads=1)
        self.assertTrue(link._consume_download())
        link._log_ok_for_test()
        self.assertFalse(link._consume_download())

    def test_5b_1_zero_means_unlimited(self):
        link = self._link(max_downloads=0)
        for _ in range(5):
            self.assertTrue(link._consume_download())

    def test_5b_3_count_equals_the_log(self):
        link = self._link(max_downloads=5)
        for _ in range(3):
            link._log_ok_for_test()
        self.assertEqual(link.download_count, 3)

    # ── 5b.5 / 5b.6: expiry deletes only when asked ────────────────────

    def test_5b_6_expiry_without_deletion_keeps_the_file(self):
        self._link(
            delete_file_on_expiry=False,
            expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        self.env["dms.public.link"]._cron_expire_links()
        self.assertTrue(self.file.exists())

    def test_5b_5_expiry_with_deletion_removes_the_file(self):
        self._link(
            delete_file_on_expiry=True,
            expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        self.env["dms.public.link"]._cron_expire_links()
        self.assertFalse(self.file.exists())

    def test_5b_5_a_missing_file_is_not_an_error(self):
        """The cron skips a gone resource and still expires the link."""
        link = self._link(
            delete_file_on_expiry=True,
            expires_at=fields.Datetime.now() - datetime.timedelta(minutes=1))
        self.file.unlink()
        count = self.env["dms.public.link"]._cron_expire_links()
        self.assertGreaterEqual(count, 1)
        self.assertTrue(link.revoked_at)

    # ── 6.x: the log ───────────────────────────────────────────────────

    def test_6_1_a_successful_access_is_logged(self):
        link = self._link()
        link._log_ok_for_test()
        self.assertEqual(len(link.access_ids), 1)
        entry = link.access_ids
        self.assertEqual(entry.outcome, "ok")
        self.assertEqual(entry.resource_id, self.file.id)
        self.assertTrue(entry.access_date)

    def test_6_2_a_refusal_is_logged(self):
        link = self._link()
        link._log_for_test("bad_password")
        self.assertEqual(link.access_ids.outcome, "bad_password")

    def test_6_3_the_log_survives_link_deletion(self):
        """6.3: ondelete='set null', not cascade."""
        link = self._link()
        link._log_ok_for_test()
        entry_id = link.access_ids.id
        link.unlink()
        entry = self.env["dms.public.link.access"].browse(entry_id)
        self.assertTrue(entry.exists())
        self.assertFalse(entry.link_id)
        self.assertEqual(entry.link_label, "test link")
