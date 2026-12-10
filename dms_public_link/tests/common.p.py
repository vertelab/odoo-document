# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

import base64

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class PublicLinkCase(TransactionCase):
    """Shared fixture: a storage, a root, a directory and a file."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.storage = cls.env["dms.storage"].create({
            "name": "Public Link Storage",
            "save_type": "database",
        })
        cls.root = cls.env["dms.directory"].create({
            "name": "Public Link Root",
            "storage_id": cls.storage.id,
            "is_root_directory": True,
        })
        cls.directory = cls.env["dms.directory"].create({
            "name": "Shared",
            "storage_id": cls.storage.id,
            "parent_id": cls.root.id,
        })
        cls.other_directory = cls.env["dms.directory"].create({
            "name": "Not Shared",
            "storage_id": cls.storage.id,
            "parent_id": cls.root.id,
        })
        cls.file = cls.env["dms.file"].create({
            "name": "shared.txt",
            "directory_id": cls.directory.id,
            "content": base64.b64encode(b"the payload"),
        })
        cls.sibling = cls.env["dms.file"].create({
            "name": "sibling.txt",
            "directory_id": cls.directory.id,
            "content": base64.b64encode(b"sibling payload"),
        })

    def _link(self, **vals):
        base = {
            "resource_model": "dms.file",
            "resource_id": self.file.id,
            "name": "test link",
        }
        base.update(vals)
        return self.env["dms.public.link"].create(base)

    def _directory_link(self, **vals):
        base = {
            "resource_model": "dms.directory",
            "resource_id": self.directory.id,
            "name": "dir link",
        }
        base.update(vals)
        return self.env["dms.public.link"].create(base)

    def _token_of(self, link):
        """Recover the token from the URL the create() returned.

        The token is not stored; the only place it exists is the URL in the
        context of the record create() returned.
        """
        url = link.url
        self.assertTrue(url, "create() did not return a URL")
        return url.rsplit("/", 1)[-1]
