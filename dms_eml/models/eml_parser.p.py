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

"""Parse a `.eml` byte string into header, body and attachments.

WHY THE STDLIB PARSER AND NOT `mail.thread.message_parse`
=========================================================
`mail.thread.message_parse` is bound to the `mail` model, returns a `msg_dict`
shaped for chatter, and would pull `mail` into this module's dependency for a
read-only view. `email.message_from_bytes` is dependency-free, and the
sanitiser we need (`odoo.tools.mail.html_sanitize`) is already in
`odoo.tools.mail` — no new dependency either way.

WHY A SEPARATE PARSER AND NOT `dms_extract._extract_email`
==========================================================
`dms_extract` owns text extraction into the OKF body — a search concern. Its
`_extract_email` takes only `text/plain` and the subject. The viewer needs
the whole message: HTML body, attachments, all headers. Two consumers of the
same stdlib parser, different responsibilities.

WHAT IS RETURNED
================
A plain dict — the parser is a pure function of the bytes, so it can be
tested without a database:

    {
        "headers": [("Subject", "Hej"), ("From", ...), ...],   # decoded, in order
        "body": "<p>…</p>" or "text…",                          # one body
        "body_is_html": True/False,
        "attachments": [{"filename": "faktura.docx", "content": b"…"}, ...],
    }

A malformed message raises `EmlParseError` — a catchable error, not a crash.
"""

import base64
import email
from email import policy

from odoo import _
from odoo.exceptions import UserError
from odoo.tools.mail import html_sanitize

# Header fields shown in the viewer, in the order they are read.
HEADER_FIELDS = ("Subject", "From", "To", "Cc", "Date")


class EmlParseError(UserError):
    """Raised when the bytes are not a parseable RFC-822 message."""


def _decode_header(message, name):
    """Return the decoded value of `name`, or None when absent."""
    value = message.get(name)
    if value is None:
        return None
    try:
        return str(value)
    except Exception:  # noqa: BLE001 — a broken header must not kill the view
        return None


def _body_and_attachments(message):
    """Return `(body, body_is_html, attachments)` for the message.

    `multipart/alternative` with both `text/plain` and `text/html` shows ONE
    body — the HTML one when present — not both concatenated. That is the
    same preference `mail.thread` encodes.
    """
    attachments = []
    body = ""
    body_is_html = False

    if message.get_content_maintype() == "text":
        # A single-part message: text/plain or text/html.
        try:
            content = message.get_content()
        except Exception as error:  # noqa: BLE001
            raise EmlParseError(_("The message body could not be decoded.")) from error
        if message.get_content_type() == "text/html":
            body = html_sanitize(content, sanitize_tags=False, strip_classes=True)
            body_is_html = True
        else:
            body = content
        return body, body_is_html, attachments

    alternative = False
    html_seen = False

    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            if part.get_content_type() == "multipart/alternative":
                alternative = True
            continue

        filename = part.get_filename()
        disposition = (part.get("content-disposition") or "").strip().lower()
        is_attachment = bool(filename) or disposition.startswith("attachment")

        if is_attachment:
            content = part.get_payload(decode=True)
            if content is None:
                # A part holding a message (a forwarded .eml) decodes to no
                # payload; get_content() gives the message object.
                try:
                    content = part.get_content()
                except Exception:  # noqa: BLE001
                    content = b""
            if isinstance(content, str):
                content = content.encode("utf-8", "replace")
            attachments.append(
                {
                    "filename": filename or "attachment",
                    "content": content or b"",
                }
            )
            continue

        content_type = part.get_content_type()

        if content_type == "text/plain" and not (alternative and body):
            try:
                content = part.get_content()
            except Exception:  # noqa: BLE001
                content = ""
            body = content
            body_is_html = False
            continue

        if content_type == "text/html":
            try:
                content = part.get_content()
            except Exception:  # noqa: BLE001
                content = ""
            if alternative and not html_seen:
                body = content
                body_is_html = True
                html_seen = True
            elif not alternative:
                body = content
                body_is_html = True
            # multipart/alternative with several html parts: keep the first.
            continue

        # Anything else (inline images, unknown parts) is shown as an
        # attachment by name — inline `cid:` rendering is out of scope.
        try:
            content = part.get_payload(decode=True)
        except Exception:  # noqa: BLE001
            content = None
        if content:
            attachments.append(
                {
                    "filename": filename or "attachment",
                    "content": content,
                }
            )

    if body_is_html:
        body = html_sanitize(body, sanitize_tags=False, strip_classes=True)

    return body, body_is_html, attachments


def parse_eml(raw):
    """Parse `.eml` bytes into `headers`, `body`, `body_is_html`, `attachments`.

    Raises `EmlParseError` when the bytes are not a parseable message.
    """
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "replace")
    if not raw:
        raise EmlParseError(_("The file is empty."))

    try:
        message = email.message_from_bytes(raw, policy=policy.default)
    except Exception as error:  # noqa: BLE001
        raise EmlParseError(_("The file is not a readable email message.")) from error

    # `message_from_bytes` is lenient and returns an object for almost any
    # bytes; a message with no headers and no content type is not an email.
    if not message.get("From") and not message.get("Subject") and not message.get("To"):
        raise EmlParseError(_("The file is not a readable email message."))

    headers = []
    for name in HEADER_FIELDS:
        value = _decode_header(message, name)
        if value:
            headers.append((name, value))

    body, body_is_html, attachments = _body_and_attachments(message)

    return {
        "headers": headers,
        "body": body or "",
        "body_is_html": body_is_html,
        "attachments": attachments,
    }


def b64encode(content):
    """Return base64 of `content` for a `dms.file.content` write."""
    return base64.b64encode(content)
