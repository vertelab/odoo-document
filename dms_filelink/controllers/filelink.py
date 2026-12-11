# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""The Filelink upload — authenticated, and the policy behind it.

WHY auth="user" AND NOT A TOKEN
===============================
A Filelink upload is a person sending a file from their own mailbox. It
should be their account, their rights, their name on the access log. The
token is a READ credential for one resource; using it to write would make
every share a write capability.

THE LINK IS STILL ANONYMOUS
===========================
The recipient has no account. The upload creates a ``dms.public.link`` and
returns its URL; the serve route stays ``auth="public"``.

THE FILE IS CREATED THE ORDINARY WAY
====================================
``dms.file.create()`` and nothing else, so the storage and encryption layers
see the file exactly as they see a form upload.
"""

import base64
import logging
from datetime import timedelta

from odoo import _, fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)


class DmsFilelinkController(http.Controller):

    @http.route(
        "/dms/filelink/policy",
        type="http",
        auth="user",
        methods=["GET"],
        csrf=False,
        sitemap=False,
    )
    def policy(self, **kwargs):
        """What the server allows. The add-on shows these as defaults."""
        get = request.env["ir.config_parameter"].sudo().get_param
        return request.make_json_response({
            "max_size_mb": int(get("dms_filelink.max_size_mb", 1024)),
            "max_days": int(get("dms_filelink.max_days", 30)),
            "default_days": int(get("dms_filelink.default_days", 7)),
            "max_downloads": int(get("dms_filelink.max_downloads", 100)),
            "default_downloads": int(get("dms_filelink.default_downloads", 10)),
        })

    @http.route(
        "/dms/filelink/upload",
        type="http",
        auth="user",
        methods=["POST"],
        csrf=False,
        sitemap=False,
    )
    def upload(self, **kwargs):
        """Store an uploaded attachment and return the link for it."""
        user = request.env.user
        upload = request.httprequest.files.get("file")
        if not upload:
            # What DID arrive? A 400 with no clue is a support ticket.
            _logger.warning(
                "dms_filelink: upload with no 'file' field. files=%s form=%s "
                "content_type=%s",
                list(request.httprequest.files.keys()),
                list(request.httprequest.form.keys()),
                request.httprequest.content_type,
            )
            return self._error("No file in the request", 400)

        payload = upload.read()
        if not payload:
            _logger.warning(
                "dms_filelink: upload of an empty file (%s)",
                upload.filename,
            )
            return self._error("Empty file", 400)

        get = request.env["ir.config_parameter"].sudo().get_param
        max_mb = int(get("dms_filelink.max_size_mb", 1024))
        if len(payload) > max_mb * 1024 * 1024:
            return self._error(
                _("The file exceeds the %(limit)s MB limit.", limit=max_mb),
                413,
            )

        # The limits are the server's decision. The add-on may send lower
        # values; anything above the maximum is refused, not clamped — a
        # silent clamp would give the user a link that does not match what
        # they asked for.
        max_days = int(get("dms_filelink.max_days", 30))
        default_days = int(get("dms_filelink.default_days", 7))
        max_downloads = int(get("dms_filelink.max_downloads", 100))
        default_downloads = int(get("dms_filelink.default_downloads", 10))

        try:
            days = int(request.params.get("days") or default_days)
            downloads = int(
                request.params.get("max_downloads") or default_downloads)
        except (TypeError, ValueError):
            _logger.warning(
                "dms_filelink: bad days/max_downloads: days=%r downloads=%r",
                request.params.get("days"),
                request.params.get("max_downloads"),
            )
            return self._error("days and max_downloads must be numbers", 400)

        if days < 1 or days > max_days:
            _logger.warning(
                "dms_filelink: days=%s outside 1..%s", days, max_days)
            return self._error(
                _("The link may live at most %(max)s days.", max=max_days), 400)
        if max_downloads and (downloads < 1 or downloads > max_downloads):
            return self._error(
                _("The link may allow at most %(max)s downloads.",
                  max=max_downloads), 400)

        directory = request.env["dms.directory"]._filelink_ensure_user_directory(
            user)
        if not directory:
            return self._error(
                _("No storage is configured for the Filelink folder."), 500)

        try:
            created = request.env["dms.file"].create({
                "name": upload.filename or _("Attachment"),
                "directory_id": directory.id,
                "content": base64.b64encode(payload),
            })
        except (UserError, ValidationError) as exc:
            return self._error(str(exc), 400)

        link = request.env["dms.public.link"].create({
            "name": _("Filelink: %(name)s", name=created.name),
            "resource_model": "dms.file",
            "resource_id": created.id,
            "expires_at": fields.Datetime.now() + timedelta(days=days),
            "max_downloads": downloads,
        })

        _logger.info(
            "dms_filelink: %s uploaded dms.file %s as link %s (%s days, %s "
            "downloads)",
            user.login, created.id, link.id, days, downloads,
        )
        return request.make_json_response({
            "ok": True,
            "url": link.url,
            "file_id": created.id,
            "link_id": link.id,
            "expires_at": link.expires_at.isoformat(),
            "max_downloads": link.max_downloads,
        }, status=201)

    @http.route(
        "/dms/filelink/revoke",
        type="http",
        auth="user",
        methods=["POST"],
        csrf=False,
        sitemap=False,
    )
    def revoke(self, **kwargs):
        """Revoke a link this user created.

        "Delete the uploaded file" in Thunderbird means "remove the link from
        the message". For a link that is a revocation: the token stops
        working on the next request.

        Scoped to the user: a link created by someone else is not found, not
        refused — a distinct answer would confirm it exists.
        """
        link_id = request.params.get("link_id")
        if not link_id:
            return self._error("No link_id in the request", 400)
        link = request.env["dms.public.link"].sudo().browse(int(link_id))
        if not link.exists() or link.created_by.id != request.env.user.id:
            return self._error("Not found", 404)
        link.action_revoke()
        return request.make_json_response({"ok": True})

    def _error(self, message, status):
        return request.make_json_response(
            {"ok": False, "error": str(message)}, status=status)
