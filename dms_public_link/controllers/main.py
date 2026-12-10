# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""The public routes.

EVERY FAILURE IS 404
====================
Unknown, expired and revoked tokens all answer the same 404 with the same
body. A distinct 403 would confirm that a token was once valid, which is the
one thing an attacker probing tokens wants to learn. The route does not
redirect on failure either — a redirect to "/" is itself a signal.

THE TOKEN IS NEVER LOGGED
=========================
A route that logs ``"token %s not found", token`` writes a working credential
into odoo.log for every probe, and the log is the one place nobody thinks to
protect. The access log records the LINK, not the token that opened it.

THE DROP IS AN ORDINARY WRITE
=============================
``_store_upload`` calls ``dms.file.create()`` and nothing else. Creating the
``ir.attachment`` directly would bypass ``dms_vault``'s ``create()`` override
— which resolves the vault from ``directory_id`` in ``vals_list`` — and the
bytes would be written in plaintext into an encrypted directory, silently.
"""

import base64
import logging
from html import escape

from odoo import _, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import content_disposition, request

_logger = logging.getLogger(__name__)

class DmsPublicLinkController(http.Controller):

    # ── The serve route ────────────────────────────────────────────────

    @http.route(
        "/dms/link/<string:token>",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        sitemap=False,
    )
    def serve(self, token, **kwargs):
        """Serve the file, or list the folder, for a valid token."""
        link = request.env["dms.public.link"]._find_by_token(token)
        if not link:
            return self._not_found()

        reason = link._refusal_reason()
        if reason:
            self._log(link, reason)
            return self._not_found()

        if link.is_drop:
            # A drop lists nothing and serves nothing. Showing a file through
            # a drop token would defeat the point of the drop.
            self._log(link, "not_found")
            return self._not_found()

        if link.password_hash:
            address = self._source_address()
            if not link._rate_limit_check(link.token_hash, address):
                # A password link without a limiter is an offline-guessable
                # KDF exposed to the internet. The refusal is a 404 like
                # every other failure — a distinct 429 would tell the
                # attacker the token is real and the guess was counted.
                self._log(link, "rate_limited")
                return self._not_found()
            password = kwargs.get("password")
            if not password:
                return self._password_prompt(link, token)
            if not link._check_password(password):
                link._rate_limit_record_failure(link.token_hash, address)
                self._log(link, "bad_password")
                return self._password_prompt(link, token, wrong=True)

        if not link._consume_download():
            self._log(link, "not_found")
            return self._not_found()

        if link.resource_model == "dms.file":
            return self._serve_file(link)
        return self._serve_directory(link)

    def _serve_file(self, link):
        resource = request.env["dms.file"].sudo().browse(link.resource_id)
        if not resource.exists():
            self._log(link, "not_found")
            return self._not_found()
        content = base64.b64decode(resource.content or b"")
        self._log(link, "ok", resource)
        return request.make_response(
            content,
            headers=[
                ("Content-Type", resource.mimetype or "application/octet-stream"),
                # content_disposition() is Odoo's own: a filename with a
                # quote or a newline would otherwise break the header.
                ("Content-Disposition",
                 content_disposition(resource.name or "file")),
                ("Cache-Control", "no-store"),
            ],
        )

    def _serve_directory(self, link):
        directory = request.env["dms.directory"].sudo().browse(link.resource_id)
        if not directory.exists():
            self._log(link, "not_found")
            return self._not_found()
        files = request.env["dms.file"].sudo().search([
            ("directory_id", "=", directory.id),
            ("is_hidden", "=", False),
        ])
        self._log(link, "ok", directory)
        # escape() on every name: a file called `<script>` is user content,
        # and this page is rendered in a visitor's browser. Without it a
        # dropped file would be a stored XSS against whoever opens the link.
        rows = "".join(
            "<li>%s</li>" % escape(f.name or "")
            for f in files
        )
        return request.make_response(
            "<!DOCTYPE html><html><body><h1>%s</h1><ul>%s</ul></body></html>"
            % (escape(directory.name or ""), rows),
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
        )

    # ── The drop route ─────────────────────────────────────────────────

    @http.route(
        "/dms/link/<string:token>/upload",
        type="http",
        auth="public",
        methods=["GET", "POST"],
        csrf=False,
        sitemap=False,
    )
    def drop(self, token, **kwargs):
        """Accept a file. List nothing."""
        link = request.env["dms.public.link"]._find_by_token(token)
        if not link:
            return self._not_found()

        reason = link._refusal_reason()
        if reason:
            self._log(link, reason)
            return self._not_found()

        if not link.is_drop:
            self._log(link, "not_found")
            return self._not_found()

        if request.httprequest.method == "GET":
            return self._upload_form(token)

        return self._store_upload(link)

    def _store_upload(self, link):
        """Store an uploaded file through ``dms.file.create()``.

        The ONLY write path. See the module docstring: creating the
        attachment directly would write plaintext into a vault.
        """
        upload = request.httprequest.files.get("file")
        if not upload:
            return request.make_response(
                "No file in the request", status=400,
                headers=[("Content-Type", "text/plain; charset=utf-8")],
            )
        payload = upload.read()
        if not payload:
            return request.make_response(
                "Empty file", status=400,
                headers=[("Content-Type", "text/plain; charset=utf-8")],
            )

        directory = request.env["dms.directory"].sudo().browse(link.resource_id)
        if not directory.exists():
            self._log(link, "not_found")
            return self._not_found()

        # The size cap is dms's own: dms.file._check_size runs on create and
        # raises. We check first so the message names the limit and no partial
        # file is left behind.
        max_mb = request.env["dms.file"].sudo()._get_binary_max_size()
        if len(payload) > max_mb * 1024 * 1024:
            self._log(link, "too_large", directory)
            return request.make_response(
                "File exceeds the %s MB limit" % max_mb, status=413,
                headers=[("Content-Type", "text/plain; charset=utf-8")],
            )

        try:
            # dms.file.create() — NOT ir.attachment.create(). The encryption
            # layer (dms_vault, when installed) resolves the vault from
            # directory_id in vals_list, which only exists on this path.
            created = request.env["dms.file"].sudo().create({
                "name": upload.filename or _("Upload"),
                "directory_id": directory.id,
                "content": base64.b64encode(payload),
            })
        except (UserError, ValidationError) as exc:
            self._log(link, "forbidden_type", directory)
            return request.make_response(
                str(exc), status=400,
                headers=[("Content-Type", "text/plain; charset=utf-8")],
            )

        self._log(link, "ok", directory)
        _logger.info(
            "dms_public_link: link %s accepted dms.file %s",
            link.id, created.id,
        )
        return request.make_response(
            "OK", status=201,
            headers=[("Content-Type", "text/plain; charset=utf-8")],
        )

    # ── Pages ──────────────────────────────────────────────────────────

    def _password_prompt(self, link, token, wrong=False):
        message = _("Wrong password.") if wrong else _("This link is protected.")
        html = """<!DOCTYPE html><html><body>
<h1>%(message)s</h1>
<form method="get" action="/dms/link/%(token)s">
<input type="password" name="password" autofocus/>
<button type="submit">Open</button>
</form></body></html>""" % {"message": message, "token": escape(token)}
        return request.make_response(
            html, status=401 if wrong else 200,
            headers=[("Content-Type", "text/html; charset=utf-8"),
                     ("Cache-Control", "no-store")],
        )

    def _upload_form(self, token):
        html = """<!DOCTYPE html><html><body>
<h1>Send a file</h1>
<form method="post" enctype="multipart/form-data"
      action="/dms/link/%(token)s/upload">
<input type="file" name="file" required/>
<button type="submit">Send</button>
</form></body></html>""" % {"token": escape(token)}
        return request.make_response(
            html,
            headers=[("Content-Type", "text/html; charset=utf-8"),
                     ("Cache-Control", "no-store")],
        )

    def _not_found(self):
        """The one failure answer. Same status, same body, every reason."""
        return request.make_response(
            "Not found", status=404,
            headers=[("Content-Type", "text/plain; charset=utf-8")],
        )

    # ── The log ────────────────────────────────────────────────────────

    def _log(self, link, outcome, resource=None):
        """Record one access. Success and refusal alike.

        Written as sudo: an anonymous visitor has no rights on the log, and
        the log is the audit trail — it must not depend on the visitor.
        """
        try:
            request.env["dms.public.link.access"].sudo().create({
                "link_id": link.id,
                "link_label": link.name,
                "resource_model": link.resource_model,
                "resource_id": link.resource_id,
                "resource_name": (resource.display_name
                                  if resource else link.resource_name),
                "outcome": outcome,
                "source_address": self._source_address(),
                "user_agent": request.httprequest.user_agent.string[:200]
                              if request.httprequest.user_agent else False,
            })
        except Exception:  # noqa: BLE001 — the log must never break a request
            _logger.exception(
                "dms_public_link: could not write access log for link %s",
                link.id,
            )

    @staticmethod
    def _source_address():
        forwarded = request.httprequest.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.httprequest.remote_addr
