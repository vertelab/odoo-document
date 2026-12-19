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

"""The `.eml` viewer and the attachment -> `dms.file` route.

WHY A HOST PAGE SERVED BY ODOO
==============================
The page needs the session and the directory access check, neither of which
an external service has. Same reasoning as the whiteboard page
(`dms_excalidraw/controllers/save.py`).

DENIAL IS 404, NOT 403
======================
A clear "not found" does not disclose the existence of a file the user may
not read. The access check is the directory's `_filtered_access`, which
returns a SUBSET — the question is whether this record survived the filter
(`record & filtered`), not whether the subset is non-empty.
"""

import base64
import logging

from markupsafe import Markup
from odoo import http
from odoo.http import request

from ..models.eml_parser import EmlParseError, parse_eml

_logger = logging.getLogger(__name__)


def _may(dms_file, operation):
    """Return True when the current user may perform `operation` on `dms_file`."""
    allowed = dms_file.with_user(request.env.user)._filtered_access(operation)
    return bool(dms_file & allowed)


class DmsEmlController(http.Controller):
    @http.route(
        "/dms_eml/view/<int:file_id>",
        auth="user",
        type="http",
        website=False,
    )
    def view_eml(self, file_id, **kwargs):
        """Render a `.eml` file in the read-only viewer."""
        dms_file = request.env["dms.file"].browse(file_id)

        if not dms_file.sudo().exists():
            return request.not_found()

        if not _may(dms_file, "read"):
            _logger.info(
                "dms_eml: user %s may not read dms.file %s",
                request.env.user.id,
                file_id,
            )
            return request.not_found()

        if (dms_file.extension or "").lower() != "eml":
            return request.not_found()

        try:
            raw = base64.b64decode(dms_file.content or "")
            parsed = parse_eml(raw)
        except (ValueError, EmlParseError) as error:
            _logger.info(
                "dms_eml: dms.file %s is not a parseable email: %s", file_id, error
            )
            return request.render(
                "dms_eml.eml_error_page",
                {
                    "file_id": dms_file.id,
                    "file_name": dms_file.name,
                    "error": str(error),
                    "back_url": self._back_url(dms_file),
                },
            )

        return request.render(
            "dms_eml.eml_view_page",
            {
                "file_id": dms_file.id,
                "file_name": dms_file.name,
                "headers": parsed["headers"],
                "body": Markup(parsed["body"]) if parsed["body_is_html"] else None,
                "body_text": None if parsed["body_is_html"] else parsed["body"],
                "attachments": parsed["attachments"],
                "back_url": self._back_url(dms_file),
            },
        )

    @http.route(
        "/dms_eml/save_attachment/<int:file_id>",
        auth="user",
        type="http",
        website=False,
        methods=["POST"],
        csrf=False,
    )
    def save_attachment(self, file_id, **kwargs):
        """Create a `dms.file` for an attachment in the `.eml`'s directory.

        The attachment is identified by its index in the parsed attachment
        list (`attachment_index`). Nothing is created until the user presses
        the button; a second press must not duplicate — an existing `dms.file`
        with the same name in the directory is returned instead.
        """
        dms_file = request.env["dms.file"].browse(file_id)

        if not dms_file.sudo().exists():
            return request.not_found()

        if not _may(dms_file, "read"):
            return request.not_found()

        if (dms_file.extension or "").lower() != "eml":
            return request.not_found()

        try:
            index = int(request.httprequest.form.get("attachment_index", "-1"))
        except (TypeError, ValueError):
            index = -1

        try:
            raw = base64.b64decode(dms_file.content or "")
            parsed = parse_eml(raw)
        except (ValueError, EmlParseError):
            return request.not_found()

        attachments = parsed["attachments"]
        if index < 0 or index >= len(attachments):
            return request.not_found()

        attachment = attachments[index]
        filename = attachment["filename"]
        directory = dms_file.directory_id

        if not directory:
            return request.not_found()

        existing = request.env["dms.file"].search(
            [
                ("directory_id", "=", directory.id),
                ("name", "=", filename),
            ],
            limit=1,
        )
        if existing:
            return request.redirect("/odoo/action-dms.action_dms_file/%s" % existing.id)

        new_file = request.env["dms.file"].create(
            {
                "name": filename,
                "directory_id": directory.id,
                "content": base64.b64encode(attachment["content"]),
            }
        )
        _logger.info(
            "dms_eml: attachment %r of dms.file %s saved as dms.file %s",
            filename,
            file_id,
            new_file.id,
        )
        return request.redirect("/odoo/action-dms.action_dms_file/%s" % new_file.id)

    @staticmethod
    def _back_url(dms_file):
        """Return the URL the back button should go to.

        The file's own directory is the place the user came from — the same
        URL DMS produces when the "Files" stat button is clicked in a
        directory form.
        """
        directory = dms_file.directory_id
        if directory:
            return "/odoo/action-dms.action_dms_directory/%s/action-dms.action_dms_file" % (
                directory.id,
            )
        return "/odoo/action-dms.action_dms_file"
