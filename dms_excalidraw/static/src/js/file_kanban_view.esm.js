// /** ********************************************************************************
//     Copyright 2026 Vertel Sverige AB (https://vertel.se).
//     License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
//  **********************************************************************************/

/**
 * The Files view's "New" button opens the "New document" wizard.
 *
 * WHY REPLACE THE DEFAULT
 * =======================
 * Odoo's `KanbanView.Buttons` renders "New" as `onCreate` — a blank
 * `dms.file` form. That form asks for a file to upload, which is not what
 * "new document" means: the user wants a document, not to attach one. The
 * wizard creates a real `.docx`/`.xlsx`/`.pptx`/`.excalidraw` from a blank
 * or a template, and collects the category, tags and access in the same
 * step.
 *
 * Upload is still available: DMS's own "Upload" button sits next to it and
 * is untouched.
 *
 * ⚠️ WHY THIS MUST NOT PATCH `FileKanbanView.Controller`
 * ======================================================
 * `dms` exports `FileKanbanView` as a PLAIN OBJECT that spreads `kanbanView`:
 *
 *     export const FileKanbanView = {
 *         ...kanbanView,
 *         buttonTemplate: "dms.KanbanButtons",
 *         Renderer: FileKanbanRenderer,
 *     };
 *
 * So `FileKanbanView.Controller` IS `kanbanView.Controller` IS
 * `KanbanController` — the class every kanban view in Odoo uses. Patching
 * `FileKanbanView.Controller.prototype` therefore patched the GLOBAL kanban
 * controller, and the "New" button on every kanban view — CRM leads,
 * projects, contacts — opened the DMS "New document" wizard.
 *
 * Verified 2026-12-11 in the browser: clicking "New" on the CRM pipeline
 * posted
 *
 *     {"action_id": "dms_excalidraw.action_new_document", ...}
 *
 * and opened `dms_excalidraw.view_dms_document_wizard_form`.
 *
 * THE FIX
 * =======
 * A subclass with its own prototype, registered as the `file_kanban`
 * controller. Only the DMS Files view uses that class, so the override stays
 * where it belongs.
 */

import {FileKanbanView} from "@dms/js/views/file_kanban_view.esm";
import {KanbanController} from "@web/views/kanban/kanban_controller";

/**
 * DMS's Files controller, with "New" opening the wizard.
 *
 * A subclass rather than a patch on the shared controller: see the note
 * above. `KanbanController` is the base every kanban view uses, and patching
 * its prototype leaks into all of them.
 */
export class FileKanbanController extends KanbanController {
    /**
     * @override
     *
     * "New" opens the wizard instead of the blank file form.
     *
     * The button in `web.KanbanView` is
     *   `t-on-click="() => this.createRecord()"`
     * — NOT `onCreate`. Patching `onCreate` (the obvious guess) does nothing;
     * the click goes straight to `/new`. Verified 2026-11-04 by watching the
     * network: the request was `dms.file/onchange`, i.e. the plain form.
     *
     * The directory comes from the domain, the same place DMS's own
     * `uploadDocument` reads it (`["directory_id", "=", id]` or `child_of`).
     * Without one the wizard shows a directory picker rather than refusing.
     */
    async createRecord() {
        const directoryId = this._currentDirectoryId();

        await this.env.services.action.doAction(
            "dms_excalidraw.action_new_document",
            {
                additionalContext: directoryId
                    ? { active_directory_id: directoryId }
                    : {},
            }
        );
    }

    /**
     * Return the directory id from the current domain, or false.
     *
     * Mirrors DMS's own `onChangeFileInput` so a change in how DMS encodes
     * the active folder only has to be made in one place upstream.
     */
    _currentDirectoryId() {
        const domain = this.props?.domain || this.env.searchModel?.domain || [];
        for (const item of domain) {
            if (
                Array.isArray(item) &&
                item.length === 3 &&
                item[0] === "directory_id" &&
                ["=", "child_of"].includes(item[1])
            ) {
                return item[2];
            }
        }
        return false;
    }
}

// DMS already registered `file_kanban`, so this MUTATES that entry rather
// than adding a second one — `registry.add` throws "Cannot add key ... it
// already exists", which broke the whole web client (verified 2026-12-11).
//
// Mutating the view object is safe: it is DMS's own entry, and only the
// Files view reads it. The controller is our subclass, NOT the shared
// `KanbanController` — that is the whole point of this file.
FileKanbanView.buttonTemplate = "dms_excalidraw.KanbanButtons";
FileKanbanView.Controller = FileKanbanController;
