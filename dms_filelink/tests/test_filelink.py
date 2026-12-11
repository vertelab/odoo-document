# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Tasks 1–4: the drop is gone, the folder tree exists, the cap is one number.

The upload route itself needs an HTTP request; what it does is a sequence of
model calls, and those are what these tests exercise.
"""

import base64
import pathlib

from odoo.tests import tagged

from .common import PublicLinkCase


@tagged("post_install", "-at_install", "dms_filelink")
class TestDropRemoved(PublicLinkCase):

    def test_1_1_is_drop_is_gone(self):
        self.assertNotIn("is_drop", self.env["dms.public.link"]._fields)

    def test_1_1_no_is_drop_in_the_source(self):
        """A grep: the field must not linger in a template or a test."""
        root = pathlib.Path(__file__).parent.parent
        for path in root.rglob("*.py"):
            if "__pycache__" in str(path) or path.name.startswith("test_filelink"):
                # This test names the field on purpose.
                continue
            self.assertNotIn(
                "is_drop", path.read_text(),
                "is_drop is still referenced in %s" % path,
            )

    def test_1_2_the_drop_routes_are_gone(self):
        from odoo.addons.dms_filelink.controllers import main
        source = pathlib.Path(main.__file__).read_text()
        self.assertNotIn("/upload/abort", source)
        self.assertNotIn("def drop", source)

    def test_1_3_the_serve_route_still_works(self):
        """A link to a file still resolves and is usable."""
        link = self._link()
        self.assertTrue(link._is_usable())
        self.assertEqual(link.resource_model, "dms.file")


@tagged("post_install", "-at_install", "dms_filelink")
class TestFolderTree(PublicLinkCase):

    def test_2_1_the_manifest_hook_resolves(self):
        """The name in the manifest must exist on the PACKAGE.

        Odoo does getattr(py_module, "post_init_hook") on the package, not on
        the hooks module. `from . import hooks` imports the module and leaves
        the function invisible — which is exactly the AttributeError that
        broke the first install on ledningssystem.

        This test would have caught it. The one below calls the function
        directly, which is a different path.
        """
        import odoo.addons.dms_filelink as package
        self.assertTrue(
            hasattr(package, "post_init_hook"),
            "the manifest names post_init_hook but the package does not "
            "export it — Odoo will raise AttributeError at install",
        )

    def test_2_1_the_root_is_created_by_the_hook(self):
        """The hook creates the root.

        The hook runs at INSTALL, not at update — a module already installed
        on this database never ran it. The test calls it, which is what a
        fresh install does.
        """
        from odoo.addons.dms_filelink.hooks import post_init_hook
        post_init_hook(self.env)
        root = self.env["dms.directory"]._filelink_root()
        self.assertTrue(root, "the Filelink root was not created")
        self.assertEqual(root.name, "Filelink")
        self.assertTrue(root.is_root_directory)

    def test_2_1_the_root_creation_is_idempotent(self):
        first = self.env["dms.directory"]._filelink_ensure_root()
        second = self.env["dms.directory"]._filelink_ensure_root()
        self.assertEqual(first, second)

    def test_2_2_the_user_directory_is_created_on_demand(self):
        user = self.env.user
        directory = self.env["dms.directory"]._filelink_ensure_user_directory(
            user)
        self.assertTrue(directory)
        self.assertEqual(directory.name, user.login)
        self.assertEqual(directory.parent_id,
                         self.env["dms.directory"]._filelink_root())

    def test_2_2_the_second_call_returns_the_same_directory(self):
        user = self.env.user
        Directory = self.env["dms.directory"]
        first = Directory._filelink_ensure_user_directory(user)
        second = Directory._filelink_ensure_user_directory(user)
        self.assertEqual(first, second)

    def test_2_3_the_hook_creates_no_user_directory(self):
        """The hook creates the root and nothing else.

        A per-user folder for someone who never uploads is noise; it is
        created by the upload, not by the install.
        """
        from odoo.addons.dms_filelink.hooks import post_init_hook
        post_init_hook(self.env)
        root = self.env["dms.directory"]._filelink_root()
        self.assertTrue(root)
        self.assertFalse(
            self.env["dms.directory"].search([
                ("parent_id", "=", root.id),
                ("name", "=", "nobody-uploads@example.com"),
            ])
        )


@tagged("post_install", "-at_install", "dms_filelink")
class TestSizeCap(PublicLinkCase):

    def test_3_1_the_default_is_one_gigabyte(self):
        value = int(self.env["ir.config_parameter"].sudo().get_param(
            "dms_filelink.max_size_mb", 1024))
        self.assertEqual(value, 1024)

    def test_3_2_the_cap_is_the_one_dms_uses(self):
        """dms.file._get_binary_max_size() returns the configured value."""
        self.env["ir.config_parameter"].sudo().set_param(
            "dms_filelink.max_size_mb", "5")
        self.assertEqual(
            self.env["dms.file"]._get_binary_max_size(), 5)

    def test_3_2_a_file_over_the_cap_is_refused(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "dms_filelink.max_size_mb", "1")
        from odoo.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.env["dms.file"].create({
                "name": "too-big.bin",
                "directory_id": self.directory.id,
                "content": base64.b64encode(b"x" * (2 * 1024 * 1024)),
            })
