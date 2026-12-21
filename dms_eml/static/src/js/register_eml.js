// /** ********************************************************************************
//     Copyright 2026 Vertel Sverige AB (https://vertel.se).
//     License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
//  **********************************************************************************/

/**
 * This module's contribution to the DMS open-capability registry.
 *
 * `dms_open` owns the kanban click on a DMS file and knows no format at all. A
 * module that owns a format tells it so; this file is the `.eml` viewer's
 * contribution — the extension and the `{field, method}` pair that opens it on
 * `dms.file`.
 *
 * WHY THIS FILE EXISTS AT ALL
 * ===========================
 * The click on a file's icon used to resolve because `dms_excalidraw` — the
 * whiteboard module — happened to list `eml` in its table. That is a
 * dependency that does not exist: on `ledningssystem`, where `dms_excalidraw`
 * is uninstalled, the `.eml` viewer had a form button and no kanban click.
 * Owning the file means naming the format.
 *
 * `field` is `can_open_in_eml`, declared on `dms.file` by this module's
 * `models/dms_file.py`; when this module is not installed the field does not
 * exist, the register call never runs, and `dms_open` falls through to the DMS
 * preview.
 *
 * ONE CAPABILITY, NOT A BACKEND LIST
 * ==================================
 * An entry in an editor preference list says "several editors serve this
 * format, try them in order" — a viewer registered there would either shadow
 * an editor or be shadowed. The `.eml` viewer is registered as a single
 * capability, so `resolve("eml")` returns a viewer entry and never an editor
 * one.
 */

import {register} from "@dms_open/js/registry";

register("eml", {
    field: "can_open_in_eml",
    method: "open_in_eml_action",
});
