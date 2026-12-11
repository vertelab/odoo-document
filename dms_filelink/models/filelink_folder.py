# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Filelink/<login>/ — where an uploaded attachment lands.

WHY A ROOT DIRECTORY AND NOT A STORAGE
======================================
A storage is a backend decision (where the bytes live). This is a folder
decision (where the files are). The customer already chose a storage;
``Filelink/`` is a folder in it.

WHY THE ROOT IS CREATED AT INSTALL AND THE PER-USER FOLDER LAZILY
=================================================================
The root is part of the feature — a user must be able to see where their
files go. A per-user folder for someone who never uploads is noise.
``_ensure_user_directory()`` is the same lazy pattern the ``dms_record``
bridges use.

WHY <login> AND NOT THE DISPLAY NAME
====================================
The login is unique and stable. A display name can change, collide, or
contain a slash.
"""

import logging

from odoo import models

_logger = logging.getLogger(__name__)

ROOT_NAME = "Filelink"


class DmsDirectory(models.Model):
    _inherit = "dms.directory"

    def _filelink_root(self):
        """The ``Filelink/`` root directory, or an empty recordset."""
        return self.sudo().search([
            ("name", "=", ROOT_NAME),
            ("is_root_directory", "=", True),
        ], limit=1)

    def _filelink_ensure_root(self):
        """Create ``Filelink/`` if it does not exist. Idempotent.

        The storage is the instance's first non-hidden one: the module does
        not own a storage, and creating one per feature is more than the
        problem needs. A customer with several storages gets the default;
        moving the folder later is a normal DMS operation.
        """
        root = self._filelink_root()
        if root:
            return root
        storage = self.env["dms.storage"].sudo().search([
            ("is_hidden", "=", False),
        ], limit=1)
        if not storage:
            _logger.warning(
                "dms_filelink: no storage to put the Filelink folder in"
            )
            return self.env["dms.directory"].browse()
        root = self.sudo().create({
            "name": ROOT_NAME,
            "storage_id": storage.id,
            "is_root_directory": True,
        })
        _logger.info(
            "dms_filelink: created the %s root directory (id=%s) in %s",
            ROOT_NAME, root.id, storage.name,
        )
        return root

    def _filelink_ensure_user_directory(self, user):
        """Return ``Filelink/<login>/``, creating it on first use."""
        root = self._filelink_ensure_root()
        if not root:
            return self.env["dms.directory"].browse()
        name = user.login or "user-%s" % user.id
        directory = self.sudo().search([
            ("name", "=", name),
            ("parent_id", "=", root.id),
        ], limit=1)
        if directory:
            return directory
        directory = self.sudo().create({
            "name": name,
            "storage_id": root.storage_id.id,
            "parent_id": root.id,
        })
        _logger.info(
            "dms_filelink: created the folder for %s (id=%s)",
            name, directory.id,
        )
        return directory
