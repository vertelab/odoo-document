// /** ********************************************************************************
//     Copyright 2026 Vertel Sverige AB (https://vertel.se).
//     License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
//  **********************************************************************************/

/**
 * The capability registry: which module serves which file extension.
 *
 * WHY A REGISTRY AND NOT A TABLE IN THIS MODULE
 * =============================================
 * The click handler for DMS files used to live in `dms_excalidraw`, together
 * with a hard-coded table naming every format any module had taught it —
 * the office extensions, `eml`, the Collabora/Euro-Office preference list. A
 * format module therefore only got its kanban click by being known to the
 * whiteboard module, which is a dependency that does not exist.
 *
 * Now the neutral module (`dms_open`) owns the click and asks THIS map. A
 * module that owns a format calls `register` from its own `static/src/js`,
 * and contributes nothing when it is not installed — its file simply never
 * runs, so its extension stays unregistered and the click falls through to
 * DMS's preview.
 *
 * TWO SHAPES, AND WHY THEY ARE NOT ONE
 * ====================================
 *
 *   register(extension, {field, method})       one capability — a viewer, or
 *                                              the sole editor of its extension
 *   register(extensions, {backends: [{field, method}]})  an editor preference
 *                                              list; several modules own one
 *                                              backend each for the same
 *                                              extension set
 *
 * `resolve` returns the backends first and the single capabilities after them,
 * so a read-only viewer can never shadow an editor. A viewer registered in the
 * backends list would be a preference list of one — that is what the two
 * shapes exist to prevent.
 *
 * WHY THE ABSENT FIELD IS STILL DETECTED BY THE CALLER
 * ====================================================
 * Registration says which extension to TRY, not whether the module is
 * installed: the capability field is still read on the record before the click
 * is served, and a read that throws means the module is not installed (see
 * `file_kanban_record.esm.js`).
 */

/** extension (lower-case, no dot) -> {backends: [{field, method}], singles: [...]} */
const capabilities = new Map();

/**
 * Return the registry key for an extension.
 */
function key(extension) {
    return String(extension || "").toLowerCase();
}

/**
 * Contribute a capability for one extension or for an extension set.
 *
 * @param {string|string[]} extension the extension (or the extension set) this
 *      capability serves, without the dot
 * @param {{field: string, method: string}|{backends: {field: string, method: string}[]}} capability
 *      one `{field, method}` pair, or a `{backends: [...]}` preference list of
 *      editors
 */
export function register(extension, capability) {
    const extensions = Array.isArray(extension) ? extension : [extension];
    for (const ext of extensions) {
        const name = key(ext);
        let entry = capabilities.get(name);
        if (!entry) {
            entry = {backends: [], singles: []};
            capabilities.set(name, entry);
        }
        if (capability.backends) {
            // Several modules own one backend each for the same office
            // extension set. Replacing would let the last module loaded win
            // and silently drop the other backend.
            entry.backends.push(...capability.backends);
        } else {
            // A second module registering the same extension becomes another
            // candidate to try, not a replacement: which of them is installed
            // is decided by the field read, not here.
            entry.singles.push({field: capability.field, method: capability.method});
        }
    }
}

/**
 * Return the capabilities to try for `extension`, in preference order.
 *
 * An empty array means no installed module registered the extension: the
 * click falls through to DMS's own preview.
 *
 * @param {string} extension without the dot
 * @returns {{field: string, method: string}[]}
 */
export function resolve(extension) {
    const entry = capabilities.get(key(extension));
    if (!entry) {
        return [];
    }
    // Backends first: an editor is preferred over a viewer, always.
    return [...entry.backends, ...entry.singles];
}
