// /** ********************************************************************************
//     Copyright 2026 Vertel Sverige AB (https://vertel.se).
//     License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
//  **********************************************************************************/

/**
 * This module's contribution to the DMS open-capability registry.
 *
 * `dms_open` owns the kanban click on a DMS file and knows no format at all.
 * A module that owns a format tells it so; this file is the whiteboard's
 * contribution — an extension and the `{field, method}` pair that opens it on
 * `dms.file`.
 *
 * `field` is `can_open_in_excalidraw`, declared on `dms.file` by this module's
 * `models/dms_file.py`; when this module is not installed the field does not
 * exist, the register call never runs, and `dms_open` falls through to the DMS
 * preview.
 *
 * ONE CAPABILITY, NOT A BACKEND LIST
 * ==================================
 * A whiteboard has exactly one editor, and it is this module. An entry in an
 * editor preference list would say "there are several editors for this format,
 * try them in order" — which would let another module's viewer shadow it (or
 * the reverse). The single form is the promise that `excalidraw` opens in
 * Excalidraw.
 *
 * The module's asset order (see `__manifest__.py`) puts the registry before
 * this file: the import below resolves `@dms_open/js/registry` through Odoo's
 * module loader, which also enforces that order.
 */

import {register} from "@dms_open/js/registry";

register("excalidraw", {
    field: "can_open_in_excalidraw",
    method: "open_in_excalidraw_action",
});
