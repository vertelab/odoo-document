import base64
import calendar
import hashlib
import json
import logging
import os
import re
import tempfile
from email.utils import formatdate
from urllib.parse import unquote, urlparse

from odoo import http
from odoo.http import request
# #if VERSION >= "20.0"
# 20.0: odoo.service.db is gone; list_dbs lives in odoo.modules.db.
from odoo.modules.db import list_dbs
# #else
from odoo.service import db
# #endif

_logger = logging.getLogger(__name__)

AUTH_HEADER = 'Basic realm="Odoo DMS WebDAV", charset="UTF-8"'

WEBDAV_METHODS = [
    "GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS",
    "PROPFIND", "MKCOL", "MOVE", "COPY", "LOCK", "UNLOCK",
]

# Preview thumbnails. Clients that draw a file listing (Nextcloud, Voyager,
# rclone-mounted folders in a file manager) otherwise download the FULL file
# to paint one small tile: a folder of 200 photos at 8 MB is 1.6 GB to show
# 200 thumbnails. The server can scale the image itself and answer with a
# small JPEG.
#
# Cached on (record id, checksum, width). The checksum is in the key on
# purpose: a changed file automatically gets a new thumbnail, so the cache
# can be process-wide without ever serving a stale preview. That is the
# opposite of `webdav_metadata_cache`, which must be request-scoped because
# its etag fields change underneath it -- here the KEY changes instead.
PREVIEW_CACHE_MAX = 512        # entries; cleared wholesale when exceeded
PREVIEW_WIDTH_DEFAULT = 256
PREVIEW_WIDTH_MAX = 2048
PREVIEW_PARAM = "dms.webdav.preview_enabled"
READONLY_PARAM = "dms_webdav.readonly"

# Methods that change something. An operator who sets dms_webdav.readonly
# wants the share to be browsable but not writable -- useful for published
# or archived material, and for mounting a DMS in a read-only viewer.
WRITE_METHODS = frozenset(
    {"PUT", "DELETE", "MKCOL", "MOVE", "COPY", "LOCK", "UNLOCK", "PROPPATCH"}
)

_PREVIEW_CACHE = {}


def _get_param(key, default=""):
    """Read an ir.config_parameter, on any edition.

    20.0 typed the API: `get_param` was removed in favour of `get_bool`,
    `get_str` and friends, and `set_param` became `set_bool`/`set_str`.
    The stored value is the same; only the accessor changed.
    """
    params = request.env["ir.config_parameter"].sudo()
    # #if VERSION >= "20.0"
    return params.get_str(key, default)
    # #else
    return params.get_param(key, default)
    # #endif


def _preview_enabled():
    """Whether to generate thumbnails at all.

    Re-encoding images costs CPU, so a customer with many large photos can
    turn this off without touching code. Defaults to on; `noupdate` on the
    data record means an operator's explicit "off" survives an upgrade.
    """
    value = _get_param(PREVIEW_PARAM, "1")
    return str(value or "1").lower() not in ("0", "false", "no", "off")


def _readonly_enabled():
    """Whether writes are refused for everybody, including administrators.

    Introduced on 20.0 as a setting that was stored but never read, so
    ticking "WebDAV Read-only" changed nothing. It is a property of the
    share, not of the user, which is why it does not consult permissions:
    an administrator sees the same 403 a visitor does. Default is off.
    """
    value = _get_param(READONLY_PARAM, "0")
    return str(value or "0").lower() in ("1", "true", "yes", "on")


def _xml_escape(value):
    """Escape a text value for inclusion in XML content.

    Names come from users, so a file called ``a&b.svg`` must not produce
    invalid XML that a client then fails to parse.
    """
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# LibreOffice's lock-file convention: `.~lock.<document name>#`, written
# beside the document it locks. Its first line is
# `<user>,<login>,<host>,<timestamp>`.
#
# This is the SECOND way LibreOffice announces a lock -- the first is
# LOCK/UNLOCK. Both are honoured; see `_lock_refusal` for the protocol path.
LOCK_FILE_RE = re.compile(r"^\.~lock\..+#$")


def _is_lock_file(name):
    """True for `.~lock.<something>#`, false for anything else.

    Deliberately narrow. Not "starts with a dot" (dotfiles are legitimate
    documents), not "is small" (43 bytes is typical, not a rule), not
    "contains lock" (a document may be called `lock-report.docx`).
    """
    return bool(LOCK_FILE_RE.match(name or ""))


def _locked_document_name(lock_name):
    """Return the document name a lock file refers to.

    `.~lock.Budget.docx#` -> `Budget.docx`. The document is looked up by this
    name in the SAME directory -- a lock file does not name a path.
    """
    if not _is_lock_file(lock_name):
        return None
    return lock_name[len(".~lock."):-1]


def _lock_holder(content):
    """Parse `<user>,<login>,<host>,<timestamp>` from a lock file.

    Returns `(name, login)`, or `(None, None)` when it cannot be parsed. A
    caller must still treat the document as locked in that case -- the file
    exists, so somebody holds it; only the holder is unknown. Guessing from a
    partial parse would be worse than saying "unknown".
    """
    if not content:
        return None, None
    try:
        first_line = content.decode("utf-8", "replace").splitlines()[0]
    except (IndexError, AttributeError):
        return None, None
    parts = first_line.split(",")
    if len(parts) < 2:
        return None, None
    name, login = parts[0].strip(), parts[1].strip()
    return (name or None), (login or None)


def _basic_auth():
    auth = request.httprequest.headers.get("Authorization", "")
    if not auth.startswith("Basic "):
        return _unauthorized()
    try:
        decoded = base64.b64decode(auth[6:]).decode("utf-8")
        login, password = decoded.split(":", 1)
    except Exception as error:
        _logger.warning(
            "[WebDAV] basic-auth decode failed: %s: %s (raw=%r)",
            type(error).__name__, error, auth[:30],
        )
        return _unauthorized()
    credential = {"type": "password", "login": login, "password": password}
    # #if VERSION >= "20.0"
    for db_name in list_dbs(force=True):
    # #else
    for db_name in db.exp_list():
    # #endif
        try:
            # #if VERSION >= "20.0"
            # 20.0 made authenticate a module-level function taking the
            # session explicitly: odoo.http.session.authenticate(session,
            # env, credential). The Session method is gone entirely.
            from odoo.http.session import authenticate as _authenticate

            auth_info = _authenticate(request.session, request.env, credential)
            # #else
            # #if VERSION >= "19.0"
            # 19.0 changed the signature to authenticate(env, credential) and
            # stopped taking a database name. Passing one makes it try to
            # call the string: TypeError: 'str' object is not callable.
            auth_info = request.session.authenticate(request.env, credential)
            # #else
            auth_info = request.session.authenticate(db_name, credential)
            # #endif
            # #endif
            if auth_info.get("uid"):
                return
            _logger.warning(
                "[WebDAV] auth returned no uid for %r on %s", login, db_name
            )
        except Exception as error:
            # Swallowing this made a 401 look like "wrong password" when the
            # real cause was anything at all. Log it.
            _logger.warning(
                "[WebDAV] auth failed for %r on %s: %s: %s",
                login,
                db_name,
                type(error).__name__,
                error,
            )
            continue
    return _unauthorized()


def _unauthorized():
    return request.make_response(
        "WebDAV: Authorization required",
        headers=[("WWW-Authenticate", AUTH_HEADER), ("Content-Type", "text/plain; charset=utf-8")],
        status=401,
    )


def _preview_http_response(thumbnail, etag):
    """Wrap thumbnail bytes in a response with cache headers."""
    return request.make_response(
        thumbnail,
        headers=[
            ("Content-Type", "image/jpeg"),
            ("Content-Length", str(len(thumbnail))),
            ("ETag", etag),
            ("Cache-Control", "private, max-age=3600"),
        ],
    )


class DmsWebdavController(http.Controller):

    @http.route(
        "/.well-known/webdav/",
        type="http",
        auth="public",
        csrf=False,
        methods=["GET", "PROPFIND", "OPTIONS"],
        strict_slashes=False,
    )
    def well_known_discovery(self):
        base_url = request.httprequest.url_root.rstrip("/")
        return request.redirect(f"{base_url}/webdav/", code=307)

    # Odoo 18 keeps only ONE route per endpoint method: ``route()`` does
    # ``routing['routes'] = [route]`` on a dict shared by every decorator
    # applied to the method, so stacking two @http.route silently discards
    # the first one. Verified on 18.0-20260701: the stacked version produced
    # a routing map containing only "/webdav/", and every sub-path 404:ed
    # before reaching the controller. Hence two methods, one route each.
    @http.route(
        "/webdav/",
        type="http",
        auth="public",
        csrf=False,
        save_session=False,
        strict_slashes=False,
        methods=WEBDAV_METHODS,
    )
    def webdav_root(self):
        return self._dispatch("")

    # NOTE: a single ``<path:...>`` segment does not match here on Odoo 18
    # (verified: /webdav/NagotX 404:ed while /webdav/ worked). Spell out the
    # depth explicitly instead of relying on path-converter fallthrough.
    @http.route(
        "/webdav/<string:seg1>",
        type="http",
        auth="public",
        csrf=False,
        save_session=False,
        strict_slashes=False,
        methods=WEBDAV_METHODS,
    )
    def webdav_depth1(self, seg1):
        return self._dispatch(seg1)

    @http.route(
        "/webdav/<string:seg1>/<path:resource_path>",
        type="http",
        auth="public",
        csrf=False,
        save_session=False,
        strict_slashes=False,
        methods=WEBDAV_METHODS,
    )
    def webdav_dispatch(self, seg1, resource_path):
        return self._dispatch(f"{seg1}/{resource_path}")

    def _dispatch(self, resource_path):
        method = request.httprequest.method
        _logger.info("[WebDAV] %s /webdav/%s", method, resource_path)

        if method == "OPTIONS":
            return self._options_response()

        auth_result = _basic_auth()
        if auth_result:
            return auth_result

        # The routes are auth="public" with save_session=False, so request.env
        # is bound to the public user and stays that way: session.authenticate()
        # updates the session, not the environment this request is running in.
        # Every _filtered_access() check below would therefore run as public
        # and deny everything. Rebind the environment to the user we just
        # authenticated as.
        request.update_env(user=request.session.uid)

        path = f"/{resource_path}" if resource_path else "/"

        # Read-only share: refuse every write before any route logic runs.
        # Checked after authentication so an anonymous PUT still gets 401 --
        # telling an unauthenticated client "forbidden" would confirm the
        # share exists and is mounted.
        if method in WRITE_METHODS and _readonly_enabled():
            _logger.info(
                "[WebDAV] %s /webdav/%s refused: share is read-only", method, resource_path
            )
            return request.make_response(
                "Forbidden: this WebDAV share is read-only",
                headers=[("Content-Type", "text/plain; charset=utf-8")],
                status=403,
            )

        if method == "PROPFIND":
            return self._propfind(path)
        elif method == "GET" or method == "HEAD":
            return self._get(path, head=(method == "HEAD"))
        elif method == "PUT":
            return self._put(path)
        elif method == "DELETE":
            return self._delete(path)
        elif method == "MKCOL":
            return self._mkcol(path)
        elif method == "MOVE":
            return self._move(path)
        elif method == "COPY":
            return self._copy(path)
        elif method == "LOCK":
            return self._lock(path)
        elif method == "UNLOCK":
            return self._unlock(path)
        else:
            return request.make_response("Method not allowed", status=405)

    def _options_response(self):
        return request.make_response(
            "",
            headers=[
                ("DAV", "1, 2"),
                ("Allow", "OPTIONS, GET, HEAD, PROPFIND, PUT, DELETE, MKCOL, MOVE, COPY, LOCK, UNLOCK"),
                ("Content-Length", "0"),
            ],
        )

    def _href(self, path, is_collection=False):
        """Build the <d:href> for a resource.

        RFC 4918 allows either an absolute URI or an absolute path. We emit
        the *path* form ("/webdav/DavTest/"), which is what davfs2, rclone
        and Windows Explorer all expect: with an absolute URI davfs2 parses
        the entry but then discards it when matching it against the
        requested collection, and FUSE_READDIR ends in EINVAL.
        """
        href = f"/webdav{path}"
        # Collections must end with a slash, otherwise clients build the
        # wrong child URLs.
        if is_collection and not href.endswith("/"):
            href += "/"
        return href

    # Every live property we can answer, in DAV: namespace, without the
    # ``d:`` prefix. The order is the order they are emitted in.
    ALL_PROPS = (
        "displayname",
        "resourcetype",
        "getcontenttype",
        "getcontentlength",
        "getetag",
        "getlastmodified",
        "creationdate",
        "supportedlock",
        "lockdiscovery",
    )

    @staticmethod
    def _rfc1123(dt):
        """Format a naive UTC datetime as an RFC 1123 HTTP date.

        Odoo stores create_date/write_date as naive UTC. ``datetime.timestamp()``
        would read a naive value as *local* time and shift it by the server's
        UTC offset, so go through ``calendar.timegm`` which is explicitly UTC.
        """
        if not dt:
            return None
        return formatdate(calendar.timegm(dt.utctimetuple()), usegmt=True)

    @staticmethod
    def _requested_props():
        """Return the property names the client asked for, or None for allprop.

        RFC 4918 9.1: the request body selects properties. A client that sends
        ``<d:propfind><d:prop><d:getetag/></d:prop></d:propfind>`` must not be
        handed a response that silently contains different properties -- that
        is how a cache decides a resource never changes. ``propname`` asks for
        names only (no values).

        Returns ``(mode, names)`` where mode is "prop", "propname" or
        "allprop". A PROPFIND without a body means allprop (RFC 4918 9.1).
        """
        raw = request.httprequest.get_data(cache=True) or b""
        text = raw.decode("utf-8", "replace").strip()
        if not text:
            return "allprop", None
        root = re.search(r"<(?:\w+:)?propfind\b[^>]*>(.*)</(?:\w+:)?propfind>", text, re.S)
        if not root:
            return "allprop", None
        body = root.group(1)
        if re.search(r"<(?:\w+:)?propname\b", body):
            return "propname", None
        prop = re.search(r"<(?:\w+:)?prop\b[^>]*>(.*?)</(?:\w+:)?prop>", body, re.S)
        if not prop:
            return "allprop", None
        names = re.findall(r"<(?:\w+:)?([A-Za-z_][\w.\-]*)\b[^>]*/?>", prop.group(1))
        # Drop namespace declarations and the prop's own children markers.
        names = [n for n in names if n.lower() not in ("prop", "xmlns")]
        return "prop", names

    def _propfind_response(self, path, record_type, record):
        """One <d:response> honouring the requested property set.

        Properties we cannot answer go into a second <d:propstat> with
        404 Not Found, as RFC 4918 9.1 requires. Omitting them entirely --
        what this server used to do -- is indistinguishable from "this
        resource has no etag", and a client that caches on etag then never
        sees a modified file.
        """
        href = self._href(path, is_collection=record_type in ("collection", "storage", "directory"))
        available, missing = self._prop_values(record, record_type)

        mode, requested = self._requested_props()
        if mode == "propname":
            wanted, missing_names = list(available), []
            block = "".join("<d:{}/>".format(n) for n in wanted)
        elif mode == "prop" and requested is not None:
            wanted = [n for n in requested if n in available]
            missing_names = [n for n in requested if n not in available]
            block = "".join(available[n] for n in wanted)
        else:
            wanted = [n for n in self.ALL_PROPS if n in available]
            missing_names = [n for n in self.ALL_PROPS if n not in available]
            block = "".join(available[n] for n in wanted)

        propstats = [
            '<d:propstat><d:prop>' + block + '</d:prop>'
            '<d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
        ]
        if missing_names:
            propstats.append(
                '<d:propstat><d:prop>'
                + "".join("<d:{}/>".format(n) for n in missing_names)
                + '</d:prop><d:status>HTTP/1.1 404 Not Found</d:status></d:propstat>'
            )

        return (
            '<d:response>'
            f'<d:href>{href}</d:href>'
            + "".join(propstats)
            + '</d:response>'
        )

    @staticmethod
    def _metadata(record):
        """Return the cached metadata for one record.

        Falls back to reading the fields directly when there is no usable
        request environment. `TestWebdavProps` calls `_prop_values` with a
        stand-in request object to test the property plumbing without HTTP,
        and that object has no `env` — an AttributeError there would make the
        property logic untestable in isolation.
        """
        env = getattr(request, "env", None)
        model_name = getattr(record, "_name", None)
        if (
            env is not None
            and model_name
            and "dms.webdav.metadata.cache" in env
        ):
            return env["dms.webdav.metadata.cache"].get(record)[
                (record._name, record.id)
            ]

        # No request environment, or a stand-in record with no `_name`:
        # read the attributes directly. `TestWebdavProps` uses a fake record
        # to test the property plumbing without HTTP, and it must keep
        # working — the property logic is worth testing in isolation.
        def attr(name):
            return getattr(record, name, None)

        return {
            "name": attr("name"),
            "mimetype": attr("mimetype"),
            "size": attr("size"),
            "checksum": attr("checksum"),
            "write_date": attr("write_date"),
            "create_date": attr("create_date"),
        }

    def _prop_values(self, record, record_type):
        """Build {propname: xml}<d:...> for everything this resource has."""
        values = {}

        def add(name, xml):
            values[name] = "<d:{}>{}</d:{}>".format(name, xml, name)

        if record_type == "collection":
            add("displayname", "DMS Root")
            add("resourcetype", "<d:collection/>")
            add("getcontenttype", "httpd/unix-directory")
            return values, list(self.ALL_PROPS)

        # Read the metadata through the request-scoped cache. A Depth:
        # infinity walk visits the same record more than once (as a child of
        # its parent, then as itself), and the permission check has already
        # touched it. The cache is scoped to ONE request on purpose -- see
        # models/webdav_metadata_cache.py for why a cross-request cache would
        # serve stale etags and silently stop a client from syncing.
        props = self._metadata(record)

        name = props["name"] or ""
        add("displayname", _xml_escape(name))
        if record_type in ("storage", "directory"):
            add("resourcetype", "<d:collection/>")
            add("getcontenttype", "httpd/unix-directory")
        elif record_type == "file":
            add("resourcetype", "")
            add("getcontenttype", _xml_escape(props["mimetype"] or "application/octet-stream"))
            add("getcontentlength", str(int(props["size"] or 0)))
            if props["checksum"]:
                # Strong validator: Odoo's checksum IS the sha1 of the bytes,
                # so it changes exactly when the content does.
                add("getetag", '"{}"'.format(props["checksum"]))

        modified = self._rfc1123(props["write_date"])
        if modified:
            add("getlastmodified", modified)
        created = self._rfc1123(props["create_date"])
        if created:
            add("creationdate", created)

        # RFC 4918 15.9: advertise what LOCK actually grants. Files take an
        # exclusive write lock, collections a shared one (see _lock()).
        scope = "exclusive" if record_type == "file" else "shared"
        add(
            "supportedlock",
            '<d:lockentry><d:lockscope><d:{} /></d:lockscope>'
            '<d:locktype><d:write /></d:locktype></d:lockentry>'.format(scope),
        )

        # RFC 4918 15.8: what lock is ACTIVE right now. A different question
        # from `supportedlock` above, and both are required:
        #
        #   supportedlock  "what lock could I take?"
        #   lockdiscovery  "what lock is held?"
        #
        # This was missing, so a client asking whether a document was locked
        # was told the property does not exist (a 404 propstat) -- which per
        # RFC 4918 9.1 means "this resource has no such property", not "no
        # locks". DMS recorded the lock in `locked_by` and nothing read it.
        add("lockdiscovery", self._lockdiscovery(record, record_type))
        return values, None

    @staticmethod
    def _overwrite_allowed():
        """RFC 4918 10.6: ``Overwrite`` defaults to ``T``, ``F`` means fail.

        If a destination exists and Overwrite is F the server must answer 412
        and leave both resources alone. With T (the default) it must replace
        the destination -- clients such as rclone rename by MOVE onto an
        existing name.
        """
        return (
            request.httprequest.headers.get("Overwrite", "T").strip().upper()
            != "F"
        )

    def _replace_destination(self, dest_record, dest_type):
        """Remove an existing destination before MOVE/COPY writes over it."""
        if dest_type == "directory" and (
            dest_record.child_directory_ids or dest_record.file_ids
        ):
            # RFC 4918 9.8.4/9.9.4: a non-empty collection can only be
            # replaced by deleting it first, which we do not do implicitly.
            return request.make_response(
                "Conflict: destination collection is not empty", status=409
            )
        dest_record.sudo().unlink()
        return None

    def _resolve(self, resolver, path):
        """Resolve a WebDAV path, tolerating a missing leading slash.

        Werkzeug strips the leading slash from ``<path:...>`` matches, so
        ``/webdav/WebdavTest`` arrives as ``WebdavTest``. ``resolve()``
        expects ``/WebdavTest``.
        """
        if not path.startswith("/"):
            path = "/" + path
        # sudo: resolve() searches dms.directory, which is filtered by the
        # ir.rule on the computed `permission_read`. Without sudo a path the
        # user cannot *see* resolves to None and the request 404s even
        # though the resource exists. Measured for uid 2:
        #     resolve("/DavTest/Docs")         -> (None, None)
        #     sudo().resolve("/DavTest/Docs")  -> ("Docs", "directory")
        # Access is enforced afterwards via _filtered_access() in _propfind().
        return resolver.sudo().resolve(path)

    @staticmethod
    def _destination_path(destination):
        """Turn a Destination header into a WebDAV path, decoded.

        ``urlparse().path`` does **not** decode percent-encoding, so RFC 4918
        clients that send ``Destination: https://host/webdav/Documents%20Storage/x``
        used to reach ``resolve("/Documents%20Storage/x")``, which never
        matches a real name. The parent was then "not found" and MOVE/COPY
        returned 409 for every destination below a name containing a space.
        Unquoting once makes both the encoded and the raw form work.

        The ``/webdav`` prefix is stripped after decoding, because a leading
        component cannot itself contain an encoded slash. Some clients send
        the bare path (``/Documents Storage/x``) instead of the full URL;
        stripping the first component unconditionally would then eat the
        storage name, so the prefix is only removed when it is really there.
        """
        dest_path = unquote(urlparse(destination).path)
        parts = dest_path.strip("/").split("/")
        if parts and parts[0] == "webdav":
            parts = parts[1:]
        if not parts or not parts[-1]:
            # No response object here on purpose: building one needs a request
            # context, which made the parse step untestable and would raise
            # RuntimeError outside a request. The caller turns the error code
            # into a response.
            return None, "Destination has no resource path"
        return "/" + "/".join(parts), None

    def _propfind_children(self, parent_path, record, resolver, depth):
        results = []
        children = []

        # Two separate traps here, both verified on 18.0-20260701:
        #
        # 1. The One2many fields (root_directory_ids, child_directory_ids,
        #    file_ids) resolve and cache their ids before sudo() applies, so
        #    they come back silently empty for users the rules filter out.
        #    Hence search() in the resolver.
        # 2. Even search() is filtered by the ir.rule on the computed
        #    `permission_read`. Measured for uid 2 (admin):
        #        search()         -> []
        #        sudo().search()  -> [3]
        #    So the resolver must run with sudo(); access is then enforced
        #    per record below via _filtered_access().
        resolver = resolver.sudo()
        if record._name == "dms.storage":
            children = resolver.list_storage(record)
        elif record._name == "dms.directory":
            children = resolver.list_directory(record)
        else:
            return results

        # ------------------------------------------------------------------
        # Batch the permission check.
        #
        # `_filtered_access()` was called once per child, in a loop. That call
        # cannot batch its SQL, so it re-runs the access-group subquery for
        # every record. Measured on luke18 2026-11-05 with 100 files in one
        # directory, cold cache:
        #
        #     per-child loop      17.8 ms
        #     one batched call     0.2 ms
        #
        # 89x for the same answer. A PROPFIND on a 100-file folder spent most
        # of its time asking the same question 100 times.
        #
        # The batched call is the SAME predicate — `_filtered_access("read")`
        # — asked once for the whole set. Grouped by model because a listing
        # mixes `dms.directory` and `dms.file`, which have different rules.
        # ------------------------------------------------------------------
        user = request.env.user
        allowed = set()
        by_model = {}
        for child_rec, _child_type in children:
            by_model.setdefault(child_rec._name, []).append(child_rec.id)
        for model_name, ids in by_model.items():
            filtered = (
                request.env[model_name]
                .with_user(user)
                .browse(ids)
                ._filtered_access("read")
            )
            allowed.update(filtered.ids)

        for child_rec, child_type in children:
            if child_rec.id not in allowed:
                continue
            child_path = f"{parent_path.rstrip('/')}/{child_rec.name}"
            results.append(self._propfind_response(child_path, child_type, child_rec))
            if depth == "infinity" and child_type == "directory":
                results.extend(self._propfind_children(child_path, child_rec, resolver, depth))
        return results

    def _propfind(self, path):
        depth = request.httprequest.headers.get("Depth", "0")
        resolver = request.env["dms.webdav.path"]

        record, record_type = self._resolve(resolver, path)

        responses = []
        if record is None and path == "/":
            responses.append(self._propfind_response("/", "collection", None))
            if depth in ("1", "infinity"):
                for storage in resolver.sudo().list_storages():
                    storage_path = f"/{storage.name}"
                    responses.append(self._propfind_response(storage_path, "storage", storage))
                    if depth == "infinity":
                        responses.extend(self._propfind_children(storage_path, storage, resolver, depth))
        elif record is not None:
            if not record.with_user(request.env.user)._filtered_access("read"):
                return request.make_response("Not Found", status=404)
            responses.append(self._propfind_response(path, record_type, record))
            if depth in ("1", "infinity"):
                responses.extend(self._propfind_children(path, record, resolver, depth))
        else:
            return request.make_response("Not Found", status=404)

        # ------------------------------------------------------------------
        # If-None-Match on PROPFIND.
        #
        # A client that already holds this resource can ask "has it changed?"
        # by sending back the etag it stored. When the validator still
        # matches, RFC 9110 13.1.2 lets us answer 304: no body, no XML, no
        # per-child work.
        #
        # ONLY for Depth: 0 and only for a FILE. A directory has no
        # `checksum`, and a collection's checksum does not cover its
        # children — a 304 for Depth: 1 would tell the client the children
        # are unchanged when they may not be. Skipping files that did change
        # is far worse than the saving.
        # ------------------------------------------------------------------
        if depth == "0" and record is not None and record_type == "file":
            checksum = getattr(record, "checksum", None)
            if_none_match = request.httprequest.headers.get("If-None-Match", "")
            if checksum and if_none_match:
                current = '"{}"'.format(checksum)
                candidates = [tag.strip() for tag in if_none_match.split(",")]
                if "*" in candidates or current in candidates:
                    return request.make_response(
                        "", status=304, headers=[("ETag", current)]
                    )

        xml = '<?xml version="1.0" encoding="utf-8"?>\n'
        xml += '<d:multistatus xmlns:d="DAV:">\n'
        xml += '\n'.join(responses)
        xml += '\n</d:multistatus>'
        # RFC 4918 §9.1: a PROPFIND response carrying a DAV:multistatus body
        # MUST use 207 Multi-Status. Returning 200 made strict clients such as
        # gvfs (GNOME Files / Nautilus) reject the collection, so davs:// mounts
        # failed even though the body was valid. Lenient clients (curl, rclone,
        # davfs2) parse the body regardless and were unaffected.
        return request.make_response(
            xml,
            status=207,
            headers=[("Content-Type", "application/xml; charset=utf-8")],
        )

    @staticmethod
    def _parse_range(range_header, total):
        """Parse a single ``Range: bytes=...`` header.

        Returns ``(start, end)`` as inclusive byte offsets, ``None`` when the
        header is absent or malformed in a way that must be ignored (RFC 9110
        lets a server serve the whole entity in that case), or the string
        ``"unsatisfiable"`` when the range lies outside the entity and the
        caller must answer 416.

        Only a single range is supported. A multi-range request is answered
        with the full entity, which the RFC permits.
        """
        if not range_header:
            return None
        value = range_header.strip()
        if not value.lower().startswith("bytes="):
            return None
        spec = value[6:].strip()
        if "," in spec or "-" not in spec:
            return None
        first, _, last = spec.partition("-")
        first, last = first.strip(), last.strip()
        if not first:
            # Suffix range: ``bytes=-500`` means the final 500 bytes.
            if not last.isdigit():
                return None
            length = int(last)
            if length == 0 or total == 0:
                return "unsatisfiable"
            return (max(total - length, 0), total - 1)
        if not first.isdigit():
            return None
        start = int(first)
        if last:
            if not last.isdigit():
                return None
            end = int(last)
            if end < start:
                return None
        else:
            end = total - 1
        if total == 0 or start >= total:
            return "unsatisfiable"
        return (start, min(end, total - 1))

    def _preview_response(self, record, payload, etag):
        """Return a scaled thumbnail for an image file, or ``None``.

        ``None`` means "not previewable" -- the caller falls back to serving
        the original, so a client asking for a preview of a PDF or a zip
        still gets a usable (if large) response instead of an error.

        The thumbnail is cached on ``(id, checksum, width)``; the checksum in
        the key is what makes a process-wide cache safe. A changed file has a
        new key, so an old thumbnail is unreachable rather than stale.
        """
        if not _preview_enabled():
            return None

        args = request.httprequest.args
        try:
            width = int(args.get("w") or PREVIEW_WIDTH_DEFAULT)
        except (TypeError, ValueError):
            width = PREVIEW_WIDTH_DEFAULT
        width = max(1, min(width, PREVIEW_WIDTH_MAX))

        mimetype = record.mimetype or ""
        if not mimetype.startswith("image/"):
            return None

        cache_key = (record.id, record.checksum, width)
        cached = _PREVIEW_CACHE.get(cache_key)
        if cached is not None:
            return _preview_http_response(cached, etag)

        try:
            # Import inside the try: an environment without Pillow must fall
            # back to the original, never fail the GET.
            from io import BytesIO

            from PIL import Image

            with Image.open(BytesIO(payload)) as image:
                image = image.convert("RGB")
                if image.width > width:
                    height = max(1, round(image.height * width / image.width))
                    image = image.resize((width, height), Image.LANCZOS)
                buffer = BytesIO()
                image.save(buffer, format="JPEG", quality=82, optimize=True)
                thumbnail = buffer.getvalue()
        except Exception as exc:  # noqa: BLE001 - never fail a GET on preview
            _logger.info(
                "[WebDAV] preview failed for %s (%s): %s",
                record.name, record.id, exc)
            return None

        if len(_PREVIEW_CACHE) > PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.clear()
        _PREVIEW_CACHE[cache_key] = thumbnail
        return _preview_http_response(thumbnail, etag)

    def _get(self, path, head=False):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        if record_type in ("storage", "directory"):
            return request.make_response("Method not allowed on collection", status=405)

        if not record.with_user(request.env.user)._filtered_access("read"):
            return request.make_response(
                "Forbidden: no read access to this resource", status=403)
        content = record.sudo().content
        if not content:
            return request.make_response("", status=204)

        last_modified = record.write_date
        last_modified_str = last_modified.strftime("%a, %d %b %Y %H:%M:%S GMT") if last_modified else ""
        etag = '"{}"'.format(record.checksum or "")
        mimetype = record.mimetype or "application/octet-stream"

        # A preview is a different representation, so it is negotiated BEFORE
        # HEAD and Range: a thumbnail is always complete, and a client that
        # asked for ?preview=1 wants the small image, not a byte range of the
        # original. Explicitly requested (``?preview=1``), never inferred from
        # ``Accept:`` -- a browser sending ``Accept: image/*`` expects the
        # original, and answering with a downscaled copy would be a different
        # representation than the one negotiated (RFC 7231 5.5.2).
        if request.httprequest.args.get("preview"):
            preview = self._preview_response(record, base64.b64decode(content), etag)
            if preview is not None:
                if head:
                    # Same rule as below: preserve Content-Length, drop body.
                    length = preview.headers.get("Content-Length")
                    preview.set_data(b"")
                    if length:
                        preview.headers["Content-Length"] = length
                return preview

        if head:
            # ``request.make_response("")`` lets werkzeug recompute
            # Content-Length to 0, which broke every client that asks how
            # large a file is. Serve HEAD through the same path as GET but
            # with an empty body and the entity length preserved.
            response = request.make_response(
                "",
                headers=[
                    ("Content-Type", mimetype),
                    ("Accept-Ranges", "bytes"),
                    ("ETag", etag),
                    ("Last-Modified", last_modified_str),
                ],
            )
            response.headers["Content-Length"] = str(int(record.size or 0))
            return response

        body = base64.b64decode(content)
        total = len(body)

        headers = [
            ("Content-Type", mimetype),
            ("Content-Length", str(total)),
            ("Accept-Ranges", "bytes"),
            ("ETag", etag),
            ("Last-Modified", last_modified_str),
        ]

        range_header = request.httprequest.headers.get("Range")
        # ``If-Range`` lets a client keep a partial download across a change:
        # honour the range only while the validator still matches.
        if_range = request.httprequest.headers.get("If-Range")
        if range_header and if_range and if_range.strip() != etag:
            range_header = None

        parsed = self._parse_range(range_header, total)
        if parsed == "unsatisfiable":
            return request.make_response(
                "",
                status=416,
                headers=[
                    ("Content-Range", "bytes */{}".format(total)),
                    ("Content-Length", "0"),
                    ("Accept-Ranges", "bytes"),
                    ("ETag", etag),
                ],
            )
        if parsed:
            start, end = parsed
            chunk = body[start:end + 1]
            return request.make_response(
                chunk,
                status=206,
                headers=[
                    ("Content-Type", mimetype),
                    ("Content-Length", str(len(chunk))),
                    ("Content-Range", "bytes {}-{}/{}".format(start, end, total)),
                    ("Accept-Ranges", "bytes"),
                    ("ETag", etag),
                    ("Last-Modified", last_modified_str),
                ],
            )

        return request.make_response(body, headers=headers)

    @staticmethod
    def _request_body():
        """Return the raw request body as bytes, whatever the Content-Type.

        Odoo's ``Dispatcher.dispatch()`` builds ``request.params`` from
        ``request.get_http_params()``, which merges ``args``, ``form`` and
        ``files``. Touching ``.form`` runs Werkzeug's form parser for any
        request that carries a ``Content-Type``
        (``want_form_data_parsed`` is true whenever ``CONTENT_TYPE`` is set),
        and that parser *consumes the stream*: the body ends up in
        ``request.params`` instead of on ``httprequest`` and the endpoint's
        signature only accepts route arguments, so the payload is logged as
        ``called ignoring args`` and dropped.

        ``curl --data-binary`` sends ``application/x-www-form-urlencoded`` by
        default, so a plain PUT looked successful (201/200) while writing
        zero bytes -- this silently emptied a live file.

        Reading the body here always yields the bytes, but the positional-arg
        capture that drops them has to be handled too, hence
        ``models.ir_http_dispatch.webserver_dispatch_keeps_body``.
        """
        return request.httprequest.get_data(cache=True)

    @staticmethod
    def _reject_form_urlencoded(body):
        """Return a 400 when a non-empty body arrived unparsed as a form.

        Belt and braces: if ``webserver_dispatch_keeps_body`` is missing (an
        Odoo patch that renames the dispatcher again) and the body was eaten,
        ``body`` is empty while ``Content-Length`` says otherwise. Writing
        nothing over a file is the one thing this route must never do
        silently, so the caller gets a 400 instead of a 0-byte overwrite.
        """
        declared = request.httprequest.content_length
        if declared and not body:
            _logger.warning(
                "[WebDAV] body missing: %s bytes declared, 0 read "
                "(Content-Type %r) -- refusing to write empty content",
                declared,
                request.httprequest.headers.get("Content-Type"),
            )
            return request.make_response(
                "Bad Request: request body was consumed by form parsing; "
                "send Content-Type: application/octet-stream",
                status=400,
            )
        return None

    @staticmethod
    def _parse_content_range(header):
        """Parse a ``Content-Range: bytes start-end/total`` header.

        Returns ``(start, end, total)`` with inclusive byte offsets, ``None``
        when the header is absent or malformed, or the string ``"status"`` for
        the ``bytes */total`` form a client uses to ask how much was received.

        Unlike ``_parse_range`` (a GET concern) a malformed header here is an
        error, not something to ignore: silently treating a chunk as a whole
        file would truncate the upload.
        """
        if not header:
            return None
        value = header.strip()
        if not value.lower().startswith("bytes "):
            return None
        spec = value[6:].strip()
        span, _, total = spec.partition("/")
        span, total = span.strip(), total.strip()
        if not total.isdigit():
            return None
        total = int(total)
        if span == "*":
            return "status"
        if "-" not in span:
            return None
        first, _, last = span.partition("-")
        first, last = first.strip(), last.strip()
        if not first.isdigit() or not last.isdigit():
            return None
        start, end = int(first), int(last)
        if end < start or end >= total:
            return None
        return (start, end, total)

    def _chunk_dir(self):
        """Directory holding in-progress chunked uploads."""

        path = os.path.join(tempfile.gettempdir(), "dms_webdav_chunks")
        os.makedirs(path, exist_ok=True)
        return path

    def _chunk_path(self, path):
        """Per-user, per-target path for an in-progress chunked upload."""

        key = "{}:{}".format(request.env.user.id, path)
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return os.path.join(self._chunk_dir(), digest)

    def _upload_id_path(self, path):
        """Sidecar recording the target path and the total size received."""
        return self._chunk_path(path) + ".meta"

    def _append_chunk(self, path, start, data, total):
        """Append one chunk, refusing anything that would corrupt the result.

        Returns True when the upload is complete, False when more chunks are
        needed. Raises ``ValueError`` on an out-of-order or oversized chunk so
        the caller can answer 409 instead of writing a broken file.
        """

        chunk_path = self._chunk_path(path)
        meta_path = self._upload_id_path(path)
        received = 0
        if os.path.exists(meta_path):
            with open(meta_path, "r", encoding="utf-8") as handle:
                meta = json.load(handle)
            if meta.get("total") != total:
                raise ValueError("total size changed mid-upload")
            received = meta.get("received", 0)
        if start != received:
            raise ValueError(
                "expected chunk at offset {}, got {}".format(received, start)
            )
        with open(chunk_path, "ab") as handle:
            handle.write(data)
        received += len(data)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"total": total, "received": received}, handle)
        return received >= total

    def _assemble_chunks(self, path):
        """Return the assembled bytes and remove the temporary files."""

        chunk_path = self._chunk_path(path)
        with open(chunk_path, "rb") as handle:
            data = handle.read()
        self._cleanup_chunks(path)
        return data

    def _cleanup_chunks(self, path):
        """Remove the temporary files of an upload, complete or abandoned."""

        for candidate in (self._chunk_path(path), self._upload_id_path(path)):
            try:
                os.unlink(candidate)
            except FileNotFoundError:
                pass

    def _put(self, path):
        content_range = request.httprequest.headers.get("Content-Range")

        # RFC 7231: a chunked upload is buffered and written once, when the last
        # chunk arrives. Writing per chunk would leave a half file behind on a
        # crash and would create one version per chunk.
        if content_range:
            parsed = self._parse_content_range(content_range)
            if parsed is None:
                return request.make_response(
                    "Bad Request: malformed Content-Range", status=400
                )
            if parsed == "status":
                return request.make_response(
                    "Bad Request: status query is not a chunk", status=400
                )
            start, end, total = parsed
            data = self._request_body()
            rejected = self._reject_form_urlencoded(data)
            if rejected:
                return rejected
            if len(data) != end - start + 1:
                return request.make_response(
                    "Bad Request: chunk length does not match Content-Range",
                    status=400,
                )
            try:
                complete = self._append_chunk(path, start, data, total)
            except ValueError as error:
                self._cleanup_chunks(path)
                return request.make_response(
                    "Conflict: {}".format(error), status=409
                )
            if not complete:
                return request.make_response(
                    "",
                    headers=[
                        ("Range", "bytes=0-{}".format(end)),
                        ("Content-Length", "0"),
                    ],
                    status=308,
                )
            data = self._assemble_chunks(path)

        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if not content_range:
            data = self._request_body()
            rejected = self._reject_form_urlencoded(data)
            if rejected:
                return rejected
        if record is not None and record_type == "file":
            if not record.with_user(request.env.user)._filtered_access("write"):
                return request.make_response(
                    "Forbidden: no write access to this resource", status=403)
            # An empty body over an existing, non-empty file is almost always a
            # client bug -- a consumed stream, a failed read, a truncated
            # upload -- and the result is indistinguishable from data loss.
            # This is how a 397923-byte SVG became 0 bytes next to a 200 OK.
            # Truncating to zero is possible on purpose by deleting the file.
            if not data and record.size:
                _logger.error(
                    "[WebDAV] refusing to empty %s (%s bytes) -- PUT carried "
                    "no content (Content-Length %s, Content-Type %r)",
                    path,
                    record.size,
                    request.httprequest.content_length,
                    request.httprequest.headers.get("Content-Type"),
                )
                return request.make_response(
                    "Conflict: refusing to overwrite a non-empty file with an "
                    "empty body",
                    status=409,
                )
            refused = self._lock_refusal(record)
            if refused:
                return refused
            record.sudo().with_context(dms_source="webdav").write(
                {"content": base64.b64encode(data)}
            )
            return request.make_response(
                "",
                headers=[("ETag", '"{}"'.format(record.checksum or ""))],
            )

        path = path.strip("/")
        *dir_parts, file_name = path.split("/")
        dir_path = "/" + "/".join(dir_parts) if dir_parts else "/"
        parent_record, parent_type = self._resolve(resolver, dir_path)

        if parent_record is None or parent_type not in ("storage", "directory"):
            return request.make_response("Bad Request: parent not found", status=409)

        if parent_type == "storage":
            return request.make_response("Bad Request: cannot create file directly under storage", status=409)

        if not parent_record.with_user(request.env.user)._filtered_access("create"):
            return request.make_response(
                "Forbidden: no create access in this directory", status=403)

        vals = {
            "name": file_name,
            "directory_id": parent_record.id,
            "content": base64.b64encode(data),
        }
        is_lock = _is_lock_file(file_name)
        if is_lock:
            # A lock file must be stored -- a client that cannot read back
            # what it wrote reports "the document could not be locked" and
            # refuses to edit -- but it is not a document.
            #
            # `active = False` is the hiding mechanism, not `is_hidden`:
            # `is_hidden` on dms.file is `related="storage_id.is_hidden"`,
            # readonly and stored, so writing it would hide the whole storage
            # (OCA dms, abstract_dms_mixin.py:15). `active` is the only
            # boolean that hides one record without touching its neighbours.
            #
            # Consequence: the lock file is absent from `search([])`, so the
            # DELETE path has to look for it with `active_test=False`.
            vals["active"] = False

        new_file = (
            request.env["dms.file"]
            .sudo()
            .with_context(dms_source="webdav")
            .create(vals)
        )

        if is_lock:
            self._apply_lock_file(new_file, parent_record, data)
        return request.make_response(
            "",
            headers=[("ETag", '"{}"'.format(new_file.checksum or ""))],
            status=201,
        )

    def _delete(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        if not record.with_user(request.env.user)._filtered_access("unlink"):
            return request.make_response(
                "Forbidden: no delete access to this resource", status=403)

        # A lock that only stops PUT is defeated by renaming or deleting.
        if record_type == "file":
            refused = self._lock_refusal(record)
            if refused:
                return refused

        if record_type == "directory":
            if record.child_directory_ids or record.file_ids:
                return request.make_response("Conflict: directory not empty", status=409)

        if record_type == "file" and _is_lock_file(record.name):
            self._release_lock_file(record)

        record.sudo().unlink()
        return request.make_response("", status=204)

    def _mkcol(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is not None:
            return request.make_response("Conflict: resource already exists", status=409)

        path = path.strip("/")
        *dir_parts, dir_name = path.split("/")
        dir_path = "/" + "/".join(dir_parts) if dir_parts else "/"
        parent_record, parent_type = self._resolve(resolver, dir_path)

        if parent_record is None:
            return request.make_response("Conflict: parent not found", status=409)
        if parent_type not in ("storage", "directory"):
            return request.make_response("Bad Request", status=405)

        if parent_type == "storage":
            if not parent_record.with_user(request.env.user)._filtered_access("create"):
                return request.make_response("Forbidden", status=403)
            # sudo: the ir.rule on dms.directory checks the *computed*
            # permission_create, which is False for a record that does not
            # exist yet — so a plain create() is always denied. The access
            # check is done above via _filtered_access("create").
            request.env["dms.directory"].sudo().create({
                "name": dir_name,
                "storage_id": parent_record.id,
                "is_root_directory": True,
            })
        else:
            if not parent_record.with_user(request.env.user)._filtered_access("create"):
                return request.make_response("Forbidden", status=403)
            request.env["dms.directory"].sudo().create({
                "name": dir_name,
                "parent_id": parent_record.id,
            })

        return request.make_response("", status=201)

    def _move(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        destination = request.httprequest.headers.get("Destination", "")
        if not destination:
            return request.make_response("Bad Request: no Destination header", status=400)

        dest_path, bad = self._destination_path(destination)
        if bad:
            return request.make_response("Bad Request: %s" % bad, status=400)

        dest_record, dest_type = self._resolve(resolver, dest_path)

        if not record.with_user(request.env.user)._filtered_access("write"):
            return request.make_response("Forbidden", status=403)

        # The SOURCE, not the destination: moving a locked file out from under
        # its holder is the same harm as overwriting it. The destination is a
        # different question -- moving INTO a locked file is caught by the
        # write that follows.
        if record_type == "file":
            refused = self._lock_refusal(record)
            if refused:
                return refused
        if dest_record is not None:
            if dest_record.id == record.id:
                # RFC 4918 9.9.2: moving a resource onto itself is a no-op.
                return request.make_response("", status=204)
            if not self._overwrite_allowed():
                return request.make_response(
                    "Precondition Failed: destination exists and Overwrite is F",
                    status=412,
                )
            rejected = self._replace_destination(dest_record, dest_type)
            if rejected:
                return rejected

        dest_path_clean = dest_path.strip("/")
        *dest_dir_parts, dest_name = dest_path_clean.split("/")
        dest_dir_path = "/" + "/".join(dest_dir_parts) if dest_dir_parts else "/"
        parent_record, parent_type = self._resolve(resolver, dest_dir_path)

        if parent_record is None or parent_type not in ("storage", "directory"):
            return request.make_response("Conflict: destination parent not found", status=409)

        if record_type in ("file", "directory"):
            # sudo: the ir.rule on dms.file checks the computed
            # permission_write, which is not evaluated for the target user
            # inside this transaction. Access was checked above.
            record.sudo().write({"name": dest_name})
            if record_type == "file" and parent_type == "directory":
                record.sudo().write({"directory_id": parent_record.id})

        return request.make_response("", status=204)

    def _copy(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        destination = request.httprequest.headers.get("Destination", "")
        if not destination:
            return request.make_response("Bad Request: no Destination header", status=400)

        dest_path, bad = self._destination_path(destination)
        if bad:
            return request.make_response("Bad Request: %s" % bad, status=400)

        dest_record, dest_type = self._resolve(resolver, dest_path)
        if dest_record is not None:
            if not self._overwrite_allowed():
                return request.make_response(
                    "Precondition Failed: destination exists and Overwrite is F",
                    status=412,
                )
            rejected = self._replace_destination(dest_record, dest_type)
            if rejected:
                return rejected

        dest_path_clean = dest_path.strip("/")
        *dest_dir_parts, dest_name = dest_path_clean.split("/")
        dest_dir_path = "/" + "/".join(dest_dir_parts) if dest_dir_parts else "/"
        parent_record, parent_type = self._resolve(resolver, dest_dir_path)

        if parent_record is None or parent_type not in ("storage", "directory"):
            return request.make_response("Conflict: destination parent not found", status=409)

        if not record.with_user(request.env.user)._filtered_access("read"):
            return request.make_response("Forbidden", status=403)

        if record_type == "file":
            if not parent_record.with_user(request.env.user)._filtered_access("create"):
                return request.make_response("Forbidden", status=403)
            request.env["dms.file"].sudo().create({
                "name": dest_name,
                "directory_id": parent_record.id,
                "content": record.sudo().content,
            })
        elif record_type == "directory":
            if not parent_record.with_user(request.env.user)._filtered_access("create"):
                return request.make_response("Forbidden", status=403)
            new_dir = request.env["dms.directory"].sudo().create({
                "name": dest_name,
                "parent_id": parent_record.id if parent_type == "directory" else False,
                "storage_id": parent_record.id if parent_type == "storage" else parent_record.storage_id.id,
                "is_root_directory": parent_type == "storage",
            })
            self._copy_directory_contents(record, new_dir)

        return request.make_response("", status=204)

    def _copy_directory_contents(self, source_dir, target_dir):
        # search() + sudo: One2many fields are filtered by the ir.rule on
        # permission_read and come back empty, and create() is denied before
        # permission_create can be computed for a new record.
        Directory = request.env["dms.directory"].sudo()
        DmsFile = request.env["dms.file"].sudo()
        for child in Directory.search([("parent_id", "=", source_dir.id)]):
            new_child = Directory.create({
                "name": child.name,
                "parent_id": target_dir.id,
            })
            self._copy_directory_contents(child, new_child)
        for file_rec in DmsFile.search([("directory_id", "=", source_dir.id)]):
            DmsFile.create({
                "name": file_rec.name,
                "directory_id": target_dir.id,
                "content": file_rec.content,
            })

    def _lock(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        if record_type in ("storage", "directory"):
            return request.make_response(
                self._lock_xml("shared", path),
                headers=[("Content-Type", "application/xml; charset=utf-8")],
            )

        if not record.with_user(request.env.user)._filtered_access("write"):
            return request.make_response("Forbidden", status=403)
        record.lock()

        return request.make_response(
            self._lock_xml("exclusive", path),
            headers=[("Content-Type", "application/xml; charset=utf-8")],
        )

    @staticmethod
    def lock_token(user_id):
        """Return the lock token for a holder.

        One function so `LOCK`, `lockdiscovery` and the `If:`-header check
        cannot disagree about the format. Weak by design -- see the design
        note: an unguessable token means storing it, which means a second lock
        state, and the security boundary here is authentication plus the
        holder check, not token secrecy.
        """
        return "opaquelocktoken:{}".format(user_id)

    @staticmethod
    def _if_tokens():
        """Return the lock tokens presented in the `If:` header.

        RFC 4918 10.4: `If: (<opaquelocktoken:...>)`. Only the token inside
        angle brackets matters here; anything else in the header is ignored.

        An unparseable header yields an empty set, which fails closed -- the
        caller then refuses the write. Parsing generously would turn a
        malformed header into a permission.
        """
        header = request.httprequest.headers.get("If", "")
        if not header:
            return set()
        return set(re.findall(r"<([^>]+)>", header))

    def _lock_refusal(self, record):
        """Return a 423 response when this request may not modify `record`.

        RFC 4918 9.10.6: a write to a locked resource without the token is
        423 Locked. Three cases are allowed through:

          * the file is not locked
          * the requester holds the lock (`locked_by` is them)
          * the request presents this lock's token

        The holder is allowed without a token on purpose: a desktop client
        does not reliably send `If:` on its first save, and refusing the holder
        would be worse than having no lock at all.
        """
        if not getattr(record, "locked_by", None):
            return None

        user = request.env.user
        if record.locked_by.id == user.id:
            return None

        if self.lock_token(record.locked_by.id) in self._if_tokens():
            return None

        return request.make_response(
            "Locked: the resource is locked by {}".format(record.locked_by.name),
            status=423,
        )

    def _apply_lock_file(self, lock_file, directory, content):
        """Mark the document a lock file names as locked (design D3/D4).

        Silent when the named document does not exist: a client may write its
        lock before the document's own create has landed, and that is not an
        error. The lock file is still stored and hidden.
        """
        document_name = _locked_document_name(lock_file.name)
        if not document_name:
            return

        document = (
            request.env["dms.file"]
            .sudo()
            .search(
                [
                    ("directory_id", "=", directory.id),
                    ("name", "=", document_name),
                ],
                limit=1,
            )
        )
        if not document:
            _logger.info(
                "[WebDAV] lock file %s names %r, which does not exist here",
                lock_file.name,
                document_name,
            )
            return

        holder_name, holder_login = _lock_holder(content)
        holder = request.env["res.users"].sudo().search(
            [("login", "=", holder_login)], limit=1
        ) if holder_login else request.env["res.users"]

        if not holder:
            # Locked, holder unknown. The file exists; somebody holds it.
            _logger.info(
                "[WebDAV] lock file %s: holder %r not found, locking anyway",
                lock_file.name,
                holder_login,
            )
            document.write({"locked_by": request.env.user.id})
            return

        document.write({"locked_by": holder.id})
        _logger.info(
            "[WebDAV] lock file %s locks dms.file %s for %s",
            lock_file.name,
            document.id,
            holder_name or holder_login,
        )

    def _release_lock_file(self, record):
        """Clear the lock a lock file asserted, when the file goes.

        Only clears a lock this file is responsible for: if the document is
        locked by someone else -- a protocol LOCK taken after the file was
        written -- that lock is not ours to clear.
        """
        document_name = _locked_document_name(record.name)
        if not document_name:
            return
        document = (
            request.env["dms.file"]
            .sudo()
            .search(
                [
                    ("directory_id", "=", record.directory_id.id),
                    ("name", "=", document_name),
                ],
                limit=1,
            )
        )
        if document and document.locked_by:
            document.write({"locked_by": None})
            _logger.info(
                "[WebDAV] lock file %s removed, dms.file %s unlocked",
                record.name,
                document.id,
            )

    def _lockdiscovery(self, record, record_type):
        """Return the `<d:lockdiscovery>` body for this resource.

        Empty when unlocked -- present and empty, never missing. A client that
        gets "no such property" cannot tell an unlocked file from a server
        that does not do locks at all.

        DMS locks are per-file (`dms.file.locked_by`). A directory or storage
        therefore always reports empty, which matches `_lock()`'s shared-scope
        answer for collections: it advertises the capability without claiming
        a lock is held.
        """
        if record_type != "file":
            return ""

        holder = getattr(record, "locked_by", None)
        if not holder:
            return ""

        return (
            "<d:activelock>"
            "<d:locktype><d:write/></d:locktype>"
            "<d:lockscope><d:exclusive/></d:lockscope>"
            "<d:depth>infinity</d:depth>"
            "<d:locktoken><d:href>{}</d:href></d:locktoken>"
            "</d:activelock>"
        ).format(self.lock_token(holder.id))

    def _lock_xml(self, lock_type, path):
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:prop xmlns:d="DAV:">'
            '<d:lockdiscovery>'
            '<d:activelock>'
            '<d:locktype><d:write/></d:locktype>'
            f'<d:lockscope><d:{lock_type}/></d:lockscope>'
            '<d:depth>infinity</d:depth>'
            '<d:locktoken><d:href>{}</d:href></d:locktoken>'
            '</d:activelock>'
            '</d:lockdiscovery>'
            '</d:prop>'
        ).format(self.lock_token(request.env.user.id))

    def _unlock(self, path):
        resolver = request.env["dms.webdav.path"]
        record, record_type = self._resolve(resolver, path)

        if record is None:
            return request.make_response("Not Found", status=404)

        if record_type == "file":
            if not record.with_user(request.env.user)._filtered_access("write"):
                return request.make_response("Forbidden", status=403)
            record.unlock()

        return request.make_response("", status=204)
