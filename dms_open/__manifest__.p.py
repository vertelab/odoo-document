# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
{
    "name": "DMS Open",
    "summary": "One neutral owner of the kanban click on a DMS file",
    "description": """
Clicking a file's icon in the DMS Files kanban opens the editor or viewer that
owns the format. This module owns that click — and nothing else.

WHY A MODULE OF ITS OWN
=======================
The click resolver lived in `dms_excalidraw`, next to a hard-coded table of
extensions: the office formats, `eml`, the Collabora/Euro-Office preference
list. Two consequences:

* A format module only got its kanban click because the whiteboard module
  happened to know its extension. A database with `dms_eml` but without
  `dms_excalidraw` showed the `.eml` viewer's form button and no kanban click
  — which is exactly the state of `ledningssystem`, where
  `dms_excalidraw` is uninstalled.
* The whiteboard module named formats it has nothing to do with.

The click is not a whiteboard feature. This module is the neutral owner: it
depends on `dms` only and names no format.

HOW A FORMAT IS CONTRIBUTED
===========================
A module that owns a format registers it from its own `static/src/js`:

    import {register} from "@dms_open/js/registry";
    register("excalidraw", {
        field: "can_open_in_excalidraw",
        method: "open_in_excalidraw_action",
    });

`field` is the computed boolean the owning module declares on `dms.file`;
`method` returns the action that opens the file. A module that is not
installed never runs its register call, so its extension stays unregistered
and the click falls through to DMS's own preview.

An editor preference list (several backends for one extension set) is
registered as `{backends: [{field, method}, ...]}`. A read-only viewer is
registered as a single `{field, method}` and is never placed in a backend
list: a viewer must not shadow an editor for the same format.

WHY THE FIELD IS STILL READ ON THE RECORD
=========================================
Registration says which extension to try. Whether the module is installed is
decided by reading the capability field on `dms.file` — a field that does not
exist throws, and that is the signal. Reading the fields together raised a 500
on every office click whenever both backends were absent, so they are read one
at a time.
""",
    "author": "Vertel Sverige AB",
    "website": "https://vertel.se",
    "category": "Productivity/Documents",
    # #if VERSION >= "19.0"
    "version": "1.0.0",
    # #else
    "version": "18.0.1.0.0",
    # #endif
    "depends": ["dms"],
    "assets": {
        # The click patch must load in the BACKEND, where the kanban view
        # lives — not in a format module's own bundle.
        #
        # ASSET ORDER: the registry first, the patch after it. The patch
        # imports the registry (`@dms_open/js/registry`), so the registry
        # module must be defined before the patch module is evaluated.
        "web.assets_backend": [
            "dms_open/static/src/js/registry.js",
            "dms_open/static/src/js/file_kanban_record.esm.js",
        ],
    },
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
