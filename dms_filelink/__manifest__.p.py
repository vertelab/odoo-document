# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
{
    "name": "DMS Filelink",
    "summary": "Public links, a drop for Filelink, and the add-on itself",
    # #if VERSION >= "19.0"
    "version": "1.0.0",
    # #else
    "version": "18.0.1.0.0",
    # #endif
    "category": "Document Management",
    "author": "Vertel Sverige AB",
    "website": "https://vertel.se",
    "license": "LGPL-3",
    "depends": ["dms"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "views/public_link_views.xml",
        "views/res_config_settings_views.xml",
        "views/dms_file_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
    "description": """
DMS Filelink
============

A token URL that opens one file or one folder without an Odoo account.

WHY A MODEL AND NOT A FIELD ON ``dms.file``
===========================================
``dms.file`` already inherits ``portal.mixin`` and carries an ``access_token``.
That token answers "may this be read" and nothing else: it never expires, it
has no password, it cannot be revoked without rotating the record, and it
leaves no trace of who used it.

A link is a *grant*, and a grant has a lifecycle independent of the thing it
grants. One file can have three links with different expiries; revoking one
must not revoke the others. That is a one-to-many relation, not a column.

WHAT A LINK IS
==============
* **Serve** — a token URL that returns the file, or lists a folder.
* **Drop** — a token URL that accepts a file and lists nothing, for customer
  intake where a sender must not see what anyone else sent.
* Optional password, optional expiry, optional download cap.
* Every access — success and refusal — is logged, and the log outlives the
  link.

WHAT IT DOES NOT DO
===================
No federated sharing (Odoo has no federation model). No public editing (an
edit needs an author, and an author needs an account). No analytics
dashboard — the log answers "who saw this", a dashboard is reporting.

THE ADD-ON LIVES IN addon/
================================
The Thunderbird add-on that this module distributes is in ``addon/`` —
source, tests and manual test. The signed ``.xpi`` is served from
``static/addon/`` by ``GET /odoo-filelink.xpi``; the deploy puts it there.
The module is what distributes and hosts the add-on, so the source sits
inside it rather than in a separate repo.

THE DROP IS AN ORDINARY WRITE
=============================
The drop calls ``dms.file.create()`` and nothing else, so every storage and
encryption layer that applies to a normal upload applies to it too. Creating
the ``ir.attachment`` directly would bypass ``dms_vault``'s ``create()``
override and write plaintext into an encrypted directory — silently.
``dms_vault`` is NOT a dependency: a customer who does not encrypt never
installs it, and the drop works for them unchanged.
    """,
}
