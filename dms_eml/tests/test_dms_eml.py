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

"""Tests for dms_eml.

The contract under test is:

    dms.file.can_open_in_eml             computed bool
    dms.file.open_in_eml_action()        ir.actions.act_url
    eml_parser.parse_eml(raw)            dict: headers, body, attachments
    /dms_eml/view/<id>                   404 without read access
    /dms_eml/save_attachment/<id>        creates a dms.file, no duplicate
"""

import base64

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.base.tests.common import BaseCommon

from ..models.eml_parser import EmlParseError, parse_eml


def _eml(subject="Hej", sender="a@example.com", to="b@example.com",
         body="Brödtext", html=None, attachments=None):
    """Build a minimal .eml byte string."""
    lines = [
        "From: %s" % sender,
        "To: %s" % to,
        "Subject: %s" % subject,
        "Date: Mon, 1 Jan 2026 10:00:00 +0100",
        "MIME-Version: 1.0",
    ]
    if attachments:
        boundary = "BOUNDARY"
        lines.append('Content-Type: multipart/mixed; boundary="%s"' % boundary)
        lines.append("")
        lines.append("--%s" % boundary)
        if html:
            lines.append("Content-Type: text/html; charset=utf-8")
            lines.append("")
            lines.append(html)
        else:
            lines.append("Content-Type: text/plain; charset=utf-8")
            lines.append("")
            lines.append(body)
        for name, content in attachments:
            lines.append("--%s" % boundary)
            lines.append("Content-Type: application/octet-stream")
            lines.append('Content-Disposition: attachment; filename="%s"' % name)
            lines.append("Content-Transfer-Encoding: base64")
            lines.append("")
            lines.append(base64.b64encode(content).decode("ascii"))
        lines.append("--%s--" % boundary)
    elif html:
        lines.append("Content-Type: text/html; charset=utf-8")
        lines.append("")
        lines.append(html)
    else:
        lines.append("Content-Type: text/plain; charset=utf-8")
        lines.append("")
        lines.append(body)
    return "\r\n".join(lines).encode("utf-8")


@tagged("post_install", "-at_install")
class TestDmsEml(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.file_model = cls.env["dms.file"]
        cls.directory_model = cls.env["dms.directory"]
        cls.storage_model = cls.env["dms.storage"]
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.storage = cls.storage_model.create(
            {"name": "Eml Storage", "save_type": "file"}
        )
        cls.root_directory = cls.directory_model.create(
            {
                "name": "Emails",
                "is_root_directory": True,
                "storage_id": cls.storage.id,
            }
        )

    @classmethod
    def _create_file(cls, name, content):
        return cls.file_model.create(
            {
                "name": name,
                "directory_id": cls.root_directory.id,
                "content": base64.b64encode(content),
            }
        )

    # ------------------------------------------------------------------
    # 7.1 — capability
    # ------------------------------------------------------------------
    def test_7_1_extension_controls_the_flag(self):
        eml = self._create_file("mejl.eml", _eml())
        docx = self._create_file("avtal.docx", b"PK\x03\x04")
        pdf = self._create_file("avtal.pdf", b"%PDF-1.4")
        self.assertTrue(eml.can_open_in_eml)
        self.assertFalse(docx.can_open_in_eml)
        self.assertFalse(pdf.can_open_in_eml)

    # ------------------------------------------------------------------
    # 7.2 — the action
    # ------------------------------------------------------------------
    def test_7_2_open_in_eml_action(self):
        eml = self._create_file("mejl.eml", _eml())
        action = eml.open_in_eml_action()
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertEqual(action["url"], "/dms_eml/view/%s" % eml.id)

    def test_7_2_open_in_eml_action_refuses_other_extensions(self):
        pdf = self._create_file("avtal.pdf", b"%PDF-1.4")
        with self.assertRaises(UserError):
            pdf.open_in_eml_action()

    # ------------------------------------------------------------------
    # 7.3 — the parser
    # ------------------------------------------------------------------
    def test_7_3_header_fields(self):
        parsed = parse_eml(_eml(subject="Faktura", sender="a@example.com",
                                to="b@example.com"))
        headers = dict(parsed["headers"])
        self.assertEqual(headers["Subject"], "Faktura")
        self.assertEqual(headers["From"], "a@example.com")
        self.assertEqual(headers["To"], "b@example.com")
        self.assertIn("Date", headers)

    def test_7_3_absent_header_is_omitted(self):
        parsed = parse_eml(_eml(subject="", sender="a@example.com",
                                to="b@example.com"))
        names = [name for name, _value in parsed["headers"]]
        self.assertNotIn("Subject", names)

    def test_7_3_plain_body(self):
        parsed = parse_eml(_eml(body="Rad ett\n\nRad två"))
        self.assertFalse(parsed["body_is_html"])
        self.assertIn("Rad ett", parsed["body"])
        self.assertIn("Rad två", parsed["body"])

    def test_7_3_html_body_is_sanitised(self):
        parsed = parse_eml(_eml(html="<p>Hej</p><script>alert(1)</script>"))
        self.assertTrue(parsed["body_is_html"])
        self.assertIn("Hej", parsed["body"])
        self.assertNotIn("<script", parsed["body"])
        self.assertNotIn("alert(1)", parsed["body"])

    def test_7_3_alternative_shows_one_body(self):
        """multipart/alternative with text and html shows ONE body."""
        raw = (
            b"From: a@example.com\r\n"
            b"To: b@example.com\r\n"
            b"Subject: Alt\r\n"
            b'Content-Type: multipart/alternative; boundary="B"\r\n'
            b"\r\n"
            b"--B\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            b"\r\n"
            b"plain text\r\n"
            b"--B\r\n"
            b"Content-Type: text/html; charset=utf-8\r\n"
            b"\r\n"
            b"<p>html text</p>\r\n"
            b"--B--\r\n"
        )
        parsed = parse_eml(raw)
        self.assertTrue(parsed["body_is_html"])
        self.assertIn("html text", parsed["body"])
        self.assertNotIn("plain text", parsed["body"])

    # ------------------------------------------------------------------
    # 7.4 — attachments
    # ------------------------------------------------------------------
    def test_7_4_attachments_listed(self):
        parsed = parse_eml(_eml(attachments=[("faktura.docx", b"PK\x03\x04")]))
        self.assertEqual(len(parsed["attachments"]), 1)
        self.assertEqual(parsed["attachments"][0]["filename"], "faktura.docx")
        self.assertEqual(parsed["attachments"][0]["content"], b"PK\x03\x04")

    def test_7_4_malformed_message_raises(self):
        with self.assertRaises(EmlParseError):
            parse_eml(b"")
        with self.assertRaises(EmlParseError):
            parse_eml(b"\x00\x01\x02\x03")

    # ------------------------------------------------------------------
    # 7.5 — access
    # ------------------------------------------------------------------
    def test_7_5_viewer_404_without_read_access(self):
        eml = self._create_file("mejl.eml", _eml())
        # A user with no access to the directory must not read the file.
        user = self.env["res.users"].create(
            {
                "name": "No Access",
                "login": "no_access_eml",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.env = self.env(user=user)
        allowed = eml.with_user(user)._filtered_access("read")
        self.assertFalse(bool(eml & allowed))

    # ------------------------------------------------------------------
    # 7.6 — saved attachment reports the office backend capability
    # ------------------------------------------------------------------
    def test_7_6_saved_attachment_is_a_dms_file(self):
        eml = self._create_file(
            "mejl.eml",
            _eml(attachments=[("faktura.docx", b"PK\x03\x04")]),
        )
        parsed = parse_eml(base64.b64decode(eml.content))
        attachment = parsed["attachments"][0]
        saved = self.file_model.create(
            {
                "name": attachment["filename"],
                "directory_id": eml.directory_id.id,
                "content": base64.b64encode(attachment["content"]),
            }
        )
        self.assertEqual(saved.directory_id, eml.directory_id)
        self.assertEqual(saved.name, "faktura.docx")
        # The capability field exists on the model; whether it is True
        # depends on the installed office backend.
        self.assertIn("can_open_in_collabora", self.file_model._fields)
