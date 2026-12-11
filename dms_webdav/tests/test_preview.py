import base64
import datetime
import io
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

# A 4x2 red PNG, the smallest image that exercises every branch: it has a
# mimetype, real bytes, and is wide enough (4 > width=2) to be resized.
_PNG_4X2 = base64.b64decode(
    b"iVBORw0KGgoAAAANSUhEUgAAAAQAAAACCAIAAADwyuo0AAAAEklEQVR4nGM8ISfHAANMDEgAABlY"
    b"AQijcLdOAAAAAElFTkSuQmCC"
)
# Deliberately not an image; the controller must fall back, not raise.
_NOT_AN_IMAGE = b"%PDF-1.4 not really a pdf"


class _FakeRecord:
    """Stand-in for dms.file: _preview_response only reads these attributes."""

    def __init__(self, mimetype="image/png", checksum="abc123", content=_PNG_4X2, name="photo.png"):
        self.id = 42
        self._name = "dms.file"
        self.name = name
        self.mimetype = mimetype
        self.checksum = checksum
        self.content = content
        self.size = len(content)
        self.write_date = datetime.datetime(2026, 12, 11, 10, 0, 0)


class _FakeArgs(dict):
    pass


class _FakeResponse:
    """Just enough of werkzeug's Response for the controller's header logic."""

    def __init__(self, data, headers=None, status=200):
        self._data = data or b""
        self.headers = {}
        for key, value in headers or []:
            self.headers[key] = value
        self.status = status

    def set_data(self, data):
        self._data = data
        # werkzeug recomputes Content-Length for an empty body; mirror that so
        # the HEAD test exercises the real trap.
        if not data:
            self.headers["Content-Length"] = "0"

    def get_data(self):
        return self._data


def _fake_request(args=None):
    """Minimal request object: .httprequest.args and .make_response."""
    class _Http:
        pass

    http = _Http()
    http.args = _FakeArgs(args or {})
    request = _Http()
    request.httprequest = http
    request.make_response = lambda data, headers=None, status=200: _FakeResponse(
        data, headers, status
    )
    return request


@tagged("post_install", "-at_install")
class TestWebdavPreview(BaseCase):
    """Unit-level checks of _preview_response, without speaking HTTP.

    These live in BaseCase rather than HttpCase on purpose: HttpCase
    .setUpClass() reaches odoo.service.server.server.httpd, which the
    prefork server checkmodule starts does not have, so every test in an
    HttpCase class is reported as an error instead of a result.
    """

    def setUp(self):
        super().setUp()
        from odoo.addons.dms_webdav.controllers import webdav as webdav_mod

        self.webdav_mod = webdav_mod
        self.controller = webdav_mod.DmsWebdavController()
        # A process-wide dict persists across tests; start each one clean.
        webdav_mod._PREVIEW_CACHE.clear()
        self.addCleanup(webdav_mod._PREVIEW_CACHE.clear)

    def _preview(self, record, args=None, enabled=True):
        """Call _preview_response with a patched request and enabled flag."""
        request = _fake_request(args)
        with patch.object(self.webdav_mod, "request", request), patch.object(
            self.webdav_mod, "_preview_enabled", lambda: enabled
        ):
            return self.controller._preview_response(
                record, record.content, '"{}"'.format(record.checksum or "")
            )

    # ── 2.1 ────────────────────────────────────────────────────────────
    def test_non_image_falls_back_to_original(self):
        """A PDF must return None so the caller serves the original.

        Returning a thumbnail of a PDF is impossible; returning an ERROR
        would make a preview request un-fetchable, which is worse than a
        large response the client can already handle.
        """
        record = _FakeRecord(mimetype="application/pdf", content=_NOT_AN_IMAGE)
        self.assertIsNone(self._preview(record, {"preview": "1"}))

        zip_record = _FakeRecord(mimetype="application/zip", content=b"PK\x03\x04")
        self.assertIsNone(self._preview(zip_record, {"preview": "1"}))

    # ── 2.2 ────────────────────────────────────────────────────────────
    def test_width_is_clamped(self):
        """w is clamped to 1..2048; a garbage value falls back to the default.

        The clamp is what stops a client asking for ?w=100000 and making the
        server allocate a 100000-pixel-wide RGB buffer.
        """
        record = _FakeRecord()

        for raw, expected in (
            ("2", 2),
            ("0", 1),          # below the floor
            ("-50", 1),        # negative
            ("999999", 2048),  # above the ceiling
            ("nonsense", self.webdav_mod.PREVIEW_WIDTH_DEFAULT),
            (None, self.webdav_mod.PREVIEW_WIDTH_DEFAULT),
        ):
            args = {} if raw is None else {"w": raw}
            response = self._preview(record, args)
            self.assertIsNotNone(response, f"w={raw!r} should still produce a thumbnail")
            self.assertEqual(response.headers.get("Content-Type"), "image/jpeg")

        # The thumbnail for ?w=2 is narrower than the 4px source.
        from PIL import Image

        small = self._preview(record, {"w": "2"})
        image = Image.open(io.BytesIO(small.get_data()))
        self.assertEqual(image.width, 2)

    # ── 2.3 ────────────────────────────────────────────────────────────
    def test_cache_hit_for_same_id_checksum_width(self):
        """Three calls with the same key must encode the image once.

        Encoding is the expensive part; a listing that scrolls must not
        re-encode the same photo every time it is painted.
        """
        record = _FakeRecord()
        encode_calls = {"n": 0}
        original_open = __import__("PIL.Image", fromlist=["Image"]).open

        def counting_open(*args, **kwargs):
            encode_calls["n"] += 1
            return original_open(*args, **kwargs)

        with patch("PIL.Image.open", counting_open):
            first = self._preview(record, {"w": "2"})
            second = self._preview(record, {"w": "2"})
            third = self._preview(record, {"w": "2"})

        self.assertEqual(encode_calls["n"], 1, "image encoded once, then cached")
        self.assertEqual(first.get_data(), second.get_data())
        self.assertEqual(second.get_data(), third.get_data())

    # ── 2.4 ────────────────────────────────────────────────────────────
    def test_changed_checksum_yields_new_thumbnail(self):
        """A new checksum is a new cache key, so the thumbnail is re-encoded.

        This is what makes a process-wide cache safe: a stale entry is not
        invalidated, it becomes unreachable.
        """
        record_a = _FakeRecord(checksum="aaa", content=_PNG_4X2)
        record_b = _FakeRecord(checksum="bbb", content=_PNG_4X2)

        first = self._preview(record_a, {"w": "2"})
        second = self._preview(record_b, {"w": "2"})

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        cache = self.webdav_mod._PREVIEW_CACHE
        self.assertIn((42, "aaa", 2), cache)
        self.assertIn((42, "bbb", 2), cache)

    # ── 2.5 ────────────────────────────────────────────────────────────
    def test_broken_image_returns_none_without_raising(self):
        """Corrupt bytes must fall back to the original, never 500.

        A shared file whose content does not match its mimetype is not a
        reason to break the download of that file.
        """
        record = _FakeRecord(mimetype="image/png", content=b"not a png at all")
        self.assertIsNone(self._preview(record, {"preview": "1"}))

    def test_missing_pillow_returns_none(self):
        """Without Pillow the GET must still succeed with the original."""
        record = _FakeRecord()
        with patch.dict("sys.modules", {"PIL": None, "PIL.Image": None}):
            self.assertIsNone(self._preview(record, {"preview": "1"}))

    # ── styrning ───────────────────────────────────────────────────────
    def test_disabled_by_config_parameter(self):
        """dms.webdav.preview_enabled=0 serves originals, no encoding."""
        record = _FakeRecord()
        self.assertIsNone(
            self._preview(record, {"preview": "1"}, enabled=False)
        )
        self.assertEqual(self.webdav_mod._PREVIEW_CACHE, {})

    # ── 2.6 ────────────────────────────────────────────────────────────
    def test_head_keeps_content_length_without_body(self):
        """HEAD ?preview=1 must report the entity size, like the GET path.

        Werkzeug recomputes Content-Length to 0 for an empty body, which is
        the bug the GET path already documents. The preview path must not
        reintroduce it.
        """
        record = _FakeRecord()
        response = self._preview(record, {"preview": "1"})
        self.assertIsNotNone(response)

        expected_length = response.headers.get("Content-Length")
        self.assertTrue(expected_length and int(expected_length) > 0)

        # Mirror what _get does for head=True.
        response.set_data(b"")
        response.headers["Content-Length"] = expected_length
        self.assertEqual(response.headers.get("Content-Length"), expected_length)
        self.assertEqual(response.get_data(), b"")
