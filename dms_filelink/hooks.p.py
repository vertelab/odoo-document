# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""post_init_hook — create the Filelink/ root directory.

WHY NOT A DATA FILE
===================
A ``dms.directory`` needs a storage, and the storage is whatever the
customer has configured. A data XML would have to name one, and naming one
in a module that does not own storage is a guess. The hook looks it up.

Idempotent: a reinstall finds the folder and does nothing.
"""

import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    root = env["dms.directory"]._filelink_ensure_root()
    if root:
        _logger.info(
            "dms_filelink: %s/ is ready (id=%s)", root.name, root.id
        )
    else:
        _logger.warning(
            "dms_filelink: could not create the Filelink folder — no storage "
            "is configured. Create one under Documents → Configuration → "
            "Storages, then restart the module."
        )
