# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Tasks 1.1–1.4: the model, the hash, the constant-time compare, two types."""

import hashlib

from odoo.tests import tagged

from .common import PublicLinkCase


@tagged("post_install", "-at_install", "dms_public_link")
class TestLinkModel(PublicLinkCase):

    def test_1_1_model_installs_with_the_fields(self):
        """1.1: the model exists and carries the declared fields."""
        link = self._link()
        self.assertTrue(link.id)
        for field_name in (
            "token_hash", "resource_model", "resource_id", "password_hash",
            "expires_at", "max_downloads", "download_count", "is_drop",
            "delete_file_on_expiry", "created_by", "revoked_at",
        ):
            self.assertIn(field_name, link._fields)

    def test_1_2_token_is_stored_hashed(self):
        """1.2: the row holds a sha256, never the token."""
        link = self._link()
        token = self._token_of(link)
        self.assertNotEqual(link.token_hash, token)
        self.assertEqual(link.token_hash, hashlib.sha256(
            token.encode()).hexdigest())
        # The token must not appear in any STORED column. `url` is a
        # non-stored compute that reads the token from the context create()
        # set, so it is excluded — that is the only place the token is meant
        # to be visible.
        stored = link.read()[0]
        stored.pop("url", None)
        self.assertNotIn(token, str(stored))

    def test_1_2_two_links_have_different_tokens(self):
        """1.2: tokens are random, not derived from anything."""
        first = self._link()
        second = self._link()
        self.assertNotEqual(first.token_hash, second.token_hash)

    def test_1_3_lookup_is_by_hash_and_rejects_near_misses(self):
        """1.3: a near-miss token does not resolve.

        The lookup is an exact match on an indexed column, so a near-miss
        cannot resolve — there is no comparison to time. The test proves the
        behaviour; the constant-time property is structural.
        """
        link = self._link()
        token = self._token_of(link)
        Link = self.env["dms.public.link"]
        self.assertEqual(Link._find_by_token(token), link)
        self.assertFalse(Link._find_by_token(token[:-1]))
        self.assertFalse(Link._find_by_token(token + "x"))
        self.assertFalse(Link._find_by_token(""))
        self.assertFalse(Link._find_by_token(None))

    def test_1_4_file_and_directory_links_both_resolve(self):
        """1.4: one model, two resource types."""
        file_link = self._link()
        dir_link = self._directory_link()
        self.assertEqual(file_link.resource_model, "dms.file")
        self.assertEqual(dir_link.resource_model, "dms.directory")
        # dms.directory._rec_name is complete_name, so the name includes the
        # parent path. dms.file has no _rec_name override, so it is `name`.
        self.assertEqual(file_link.resource_name, "shared.txt")
        self.assertIn("Shared", dir_link.resource_name)

    def test_1_4_a_deleted_resource_does_not_break_the_link_name(self):
        """1.4: the link survives the resource; the name says it is gone."""
        link = self._link()
        self.file.unlink()
        self.assertIn("deleted", link.resource_name)
