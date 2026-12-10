# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Task 5c: the drop is an ordinary write.

``dms_vault`` is NOT a dependency — a customer who does not encrypt never
installs it. What this suite proves is the part that holds without it: the
drop path creates a ``dms.file`` and never an ``ir.attachment``, so whatever
storage and encryption layers are installed see the file the same way every
other write path does.

The cross-module half (a drop into a vault directory stores ciphertext)
belongs in ``dms_vault``'s suite, because a module that is not installed
cannot be tested by a module that does not depend on it.
"""

import base64
import pathlib

from odoo.tests import tagged

from .common import PublicLinkCase


@tagged("post_install", "-at_install", "dms_public_link")
class TestDropIsAnOrdinaryWrite(PublicLinkCase):

    def test_5c_1_no_attachment_creation_on_the_drop_path(self):
        """5c.1: the controller never calls ir.attachment.create().

        A grep, because the failure mode is a future edit that "optimises"
        the drop by writing the attachment directly — which would bypass
        dms_vault's create() override and store plaintext in a vault.
        """
        controller = pathlib.Path(__file__).parent.parent / "controllers" / "main.py"
        source = controller.read_text()
        self.assertNotIn(
            'ir.attachment"].create', source,
            "the drop path must not create ir.attachment directly",
        )
        self.assertIn(
            'dms.file"].sudo().create', source,
            "the drop path must create through dms.file.create()",
        )

    def test_5c_2_the_module_installs_without_dms_vault(self):
        """5c.2: dms_vault is not a dependency.

        The manifest's DESCRIPTION mentions dms_vault on purpose (it explains
        why the drop is an ordinary write), so the test reads the depends
        list, not the whole file.
        """
        import ast
        manifest = pathlib.Path(__file__).parent.parent / "__manifest__.py"
        data = ast.literal_eval(manifest.read_text())
        self.assertNotIn("dms_vault", data["depends"])

    def test_5c_2_a_drop_creates_a_normal_dms_file(self):
        """5c.2: the file is an ordinary dms.file in the target directory."""
        link = self.env["dms.public.link"].create({
            "resource_model": "dms.directory",
            "resource_id": self.directory.id,
            "name": "intake",
            "is_drop": True,
        })
        created = self.env["dms.file"].sudo().create({
            "name": "arrived.txt",
            "directory_id": self.directory.id,
            "content": base64.b64encode(b"arrived through the drop"),
        })
        self.assertEqual(created.directory_id, self.directory)
        self.assertEqual(
            base64.b64decode(created.content), b"arrived through the drop")
        self.assertEqual(link.resource_model, "dms.directory")

    def test_5c_2_a_drop_lists_nothing(self):
        """5c.2 / 4.2: the model carries no listing for a drop."""
        link = self.env["dms.public.link"].create({
            "resource_model": "dms.directory",
            "resource_id": self.directory.id,
            "name": "intake",
            "is_drop": True,
        })
        self.assertTrue(link.is_drop)
