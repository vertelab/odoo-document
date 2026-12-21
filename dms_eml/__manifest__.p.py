# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Management Solution
#    Copyright (C) 2026- Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

{
    "name": "DMS Document: Email (.eml)",
    "summary": "Read .eml files from DMS in a read-only viewer",
    "description": """
Opens a `.eml` file in DMS in a read-only viewer: header, body and attachments.

WHY A VIEWER AND NOT AN EDITOR
==============================
A `.eml` is not an office format. Neither office backend supports it —
Euro-Office's format list has no `eml`, Collabora's `cool_extensions` has no
`eml` — and DMS's built-in preview does not know `message/rfc822`. A file
uploaded as `.eml` is listed, downloadable and searchable (`dms_extract`
already extracts its text), but clicking it produces nothing.

An email is read, not edited. So this module adds a read-only viewer rather
than an editor: the same capability shape as `dms_excalidraw` and
`dms_collabora` (`can_open_in_eml` + `open_in_eml_action()`), served by a
host page the way the whiteboard page is.

WHY IT IS NOT PART OF dms_extract
=================================
`dms_extract` owns text extraction into the OKF body — a search concern. Its
`_extract_email` takes only `text/plain` and the subject; the viewer needs the
whole message (HTML body, attachments, all headers). Two consumers of the
same stdlib parser, different responsibilities. Keeping them apart stops a
future consolidation from dropping one of the two functions.

ATTACHMENTS BECOME DMS DOCUMENTS ON BUTTON PRESS
================================================
The viewer lists the attachments. A "Save as document" button creates a
`dms.file` in the same directory as the `.eml` with the attachment's bytes —
which makes the attachment inherit DMS access, retention, search and backup,
and openable in whichever office backend is installed.

WHAT IS NOT SUPPORTED
=====================
`.msg` (Outlook, OLE2 — a different format with the same binary-decoding
trap as `.xls`), editing an email, and rendering inline `cid:` images.
""",
    "author": "Vertel Sverige AB",
    "website": "https://vertel.se",
    "category": "Productivity/Documents",
    # #if VERSION >= "19.0"
    "version": "1.0.0",
    # #else
    "version": "18.0.1.0.0",
    # #endif
    "depends": ["dms", "dms_open"],
    "data": [
        "views/dms_file_view.xml",
        "views/eml_view_page.xml",
    ],
    "assets": {
        # This module's contribution to the dms_open capability registry: the
        # `eml` extension and the `{can_open_in_eml, open_in_eml_action}` pair
        # that opens the viewer. It loads in the BACKEND because that is where
        # the kanban click is resolved. `dms_open`'s own manifest puts the
        # registry in the same bundle, and its dependency on this module makes
        # the registry load before this file.
        "web.assets_backend": [
            "dms_eml/static/src/js/register_eml.js",
        ],
    },
    "license": "AGPL-3",
    "installable": True,
    "application": False,
    "auto_install": False,
}
