// /** ********************************************************************************
//     Copyright 2026 Vertel Sverige AB (https://vertel.se).
//     License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
//  **********************************************************************************/

/**
 * This module's contribution to the DMS open-capability registry.
 *
 * `dms_open` owns the kanban click on a DMS file and knows no format at all.
 * This file is Collabora's contribution: the office extension set and the
 * `{field, method}` pair that opens one of those documents in Collabora.
 *
 * WHY THE EXTENSION SET AND NOT A SINGLE EXTENSION
 * ================================================
 * The office formats are one set of extensions served by several editors
 * (`collabora`, `euro_office`). Each editor module contributes its own backend
 * entry to the same set; the registry APPENDS backends instead of replacing
 * them, so which backend is actually installed is decided when the capability
 * field is read on the record — not by the order the modules loaded in.
 *
 * WHY `backends` AND NOT A SINGLE CAPABILITY
 * ==========================================
 * `register(ext, {field, method})` describes the only way to open the format —
 * what a read-only viewer is. An office format has a preference list of
 * editors. Registering Collabora in the single shape would turn it into "the"
 * reader of `.docx`, which is a statement about the format that no one module
 * can make.
 *
 * `field` is `can_open_in_collabora`, declared on `dms.file` by this module's
 * `models/dms_file.py`. When this module is not installed the register call
 * never runs, the backend entry is absent, and `dms_open` falls through to the
 * next backend or to the DMS preview.
 */

import {register} from "@dms_open/js/registry";

/**
 * The office extension set — the same extensions the click table named before
 * the resolver moved here. A document with one of these extensions is served
 * by whichever office backend is installed; the field read on the record
 * decides.
 */
const OFFICE_EXTENSIONS = [
    "docx",
    "docxf",
    "xlsx",
    "pptx",
    "odt",
    "ods",
    "odp",
];

register(OFFICE_EXTENSIONS, {
    backends: [
        {
            field: "can_open_in_collabora",
            method: "open_in_collabora_action",
        },
    ],
});
