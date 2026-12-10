# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""dms.public.link — a grant, not a field on the resource.

WHY A SEPARATE MODEL
====================
``dms.file`` already inherits ``portal.mixin`` and carries ``access_token``.
That token is a UUID on the resource: it never expires, has no password,
cannot be revoked without rotating the record, and leaves no trace of who
used it. Everything a link needs would be a column on ``dms.file`` that is
meaningless for 99.9 % of files.

A grant has a lifecycle independent of the thing it grants. One file can have
three links with different expiries; revoking one must not revoke the others.
That is a one-to-many relation.

THE TOKEN IS STORED HASHED
==========================
``token_hash = sha256(token)``, looked up by exact match. The token itself is
returned once, at creation, and never again. A bearer credential with no
payload has nothing to read back out of it, so there is no reason to be able
to — and a database dump must not yield working links.

Why sha256 and not a slow KDF: the token is 256 bits from ``secrets``, not a
human password. A slow KDF protects low-entropy secrets; here it would only
slow every request for nothing. The PASSWORD field, which *is* low-entropy, is
hashed with Odoo's own helper.
"""

import datetime
import hashlib
import logging
import secrets

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

#: Token length in bytes. 32 bytes = 256 bits, rendered as 64 hex characters.
TOKEN_BYTES = 32

#: Failed attempts allowed per (token, address) per window.
RATE_LIMIT_ATTEMPTS = 10

#: Window length in minutes.
RATE_LIMIT_WINDOW_MINUTES = 15

#: Outcomes recorded in the access log.
OUTCOMES = [
    ("ok", "Served"),
    ("bad_password", "Wrong password"),
    ("expired", "Expired"),
    ("revoked", "Revoked"),
    ("not_found", "Not found"),
    ("rate_limited", "Rate limited"),
    ("too_large", "Too large"),
    ("forbidden_type", "Forbidden type"),
]


#: Tokens created in this process, by link id.
#:
#: NOT a field: an ORM field would be serialised by read() and land in every
#: log and export. NOT an attribute on the record: Odoo recordsets are
#: read-only and refuse attribute assignment. This dict has the lifetime the
#: token should have — it disappears with the worker, and nothing persists it.
#:
#: The dict is bounded: create() is the only writer and the controller reads
#: immediately, so it holds at most the links created since the worker
#: started. A long-running worker would grow it; the cap below keeps that
#: bounded without a cron.
_TOKEN_BY_LINK = {}
_TOKEN_CACHE_MAX = 1000


def hash_token(token):
    """Return the stored form of ``token``.

    A plain sha256, not a KDF: the token is high-entropy. The function exists
    so there is exactly one place that decides how a token is stored.
    """
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


class DmsPublicLink(models.Model):
    _name = "dms.public.link"
    _description = "DMS Public Link"
    _order = "create_date desc, id desc"

    name = fields.Char(
        string="Label",
        help="A name for the link, so the person who created it can tell "
             "three links to the same file apart.",
    )
    token_hash = fields.Char(
        string="Token Hash",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        help="sha256 of the token. The token itself is never stored.",
    )
    # ── The resource ───────────────────────────────────────────────────
    #
    # Two resource types, one model. ``resource_id`` is a plain Integer and
    # NOT a Many2one, because a link must survive the file: a grant that was
    # handed out is a fact whether or not the document still exists.
    resource_model = fields.Selection(
        [("dms.file", "File"), ("dms.directory", "Directory")],
        string="Resource Type",
        required=True,
        readonly=True,
    )
    resource_id = fields.Integer(
        string="Resource ID",
        required=True,
        readonly=True,
        index=True,
    )
    resource_name = fields.Char(
        string="Resource",
        compute="_compute_resource_name",
        help="The name of the file or directory, or a note that it is gone.",
    )
    # ── The grant ──────────────────────────────────────────────────────
    is_drop = fields.Boolean(
        string="Upload only",
        help="A drop accepts files and lists nothing. For customer intake: "
             "the sender must not see what anyone else sent.",
    )
    password = fields.Char(
        string="Password",
        help="Optional. Leave empty for a link that needs only the token.",
    )
    password_hash = fields.Char(
        string="Password Hash",
        readonly=True,
        copy=False,
        help="Hashed with Odoo's own helper. The clear password is never "
             "stored.",
    )
    expires_at = fields.Datetime(
        string="Expires At",
        help="Optional. An expired link answers 404 like a link that never "
             "existed — a distinct answer would confirm it was once valid.",
    )
    max_downloads = fields.Integer(
        string="Max Downloads",
        default=0,
        help="0 = unlimited. The cap is checked before the bytes are served, "
             "and the increment is serialised on this row.",
    )
    download_count = fields.Integer(
        string="Downloads",
        compute="_compute_download_count",
        store=True,
        help="The number of successful accesses in the log. Recomputed from "
             "the log, so it cannot drift from what the log shows.",
    )
    delete_file_on_expiry = fields.Boolean(
        string="Delete the file when the link expires",
        help="Off by default: a link to a customer's own document must not "
             "delete the document. When on, the file is removed through "
             "dms.file.unlink(), so the directory's trash retention applies.",
    )
    # ── Lifecycle ──────────────────────────────────────────────────────
    created_by = fields.Many2one(
        "res.users",
        string="Created By",
        default=lambda self: self.env.user,
        readonly=True,
    )
    revoked_at = fields.Datetime(
        string="Revoked At",
        readonly=True,
        copy=False,
    )
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [("active", "Active"), ("expired", "Expired"), ("revoked", "Revoked")],
        compute="_compute_state",
        store=True,
        readonly=True,
    )
    access_ids = fields.One2many(
        "dms.public.link.access",
        "link_id",
        string="Access Log",
    )
    ok_access_ids = fields.One2many(
        "dms.public.link.access",
        "link_id",
        string="Served Accesses",
        domain=[("outcome", "=", "ok")],
        help="The successful accesses, which is what the download count "
             "counts. A separate field so the compute depends on a value "
             "that changes when a row is created — a depends on "
             "'access_ids.outcome' does not fire on create.",
    )
    url = fields.Char(
        string="URL",
        compute="_compute_url",
        store=False,
        help="The token URL. Only meaningful on the record returned by "
             "create() — the token is not stored, so it cannot be rebuilt.",
    )


    _sql_constraints = [
        ("token_hash_uniq", "unique(token_hash)", "The token must be unique."),
    ]

    # ── Compute ────────────────────────────────────────────────────────

    @api.depends("resource_model", "resource_id")
    def _compute_resource_name(self):
        for record in self:
            record.resource_name = record._resource_display_name()

    def _resource_display_name(self):
        self.ensure_one()
        if not self.resource_model or not self.resource_id:
            return False
        resource = self.env[self.resource_model].sudo().browse(self.resource_id)
        if not resource.exists():
            return _("%(model)s #%(id)s (deleted)",
                     model=self.resource_model, id=self.resource_id)
        return resource.display_name

    @api.depends("ok_access_ids")
    def _compute_download_count(self):
        for record in self:
            record.download_count = len(record.ok_access_ids)

    @api.depends("expires_at", "revoked_at")
    def _compute_state(self):
        now = fields.Datetime.now()
        for record in self:
            if record.revoked_at:
                record.state = "revoked"
            elif record.expires_at and record.expires_at <= now:
                record.state = "expired"
            else:
                record.state = "active"

    def _compute_url(self):
        for record in self:
            # The token is not stored. A URL is only meaningful while the
            # token is still in this worker's memory, which is the window
            # between create() and the caller reading it.
            token = _TOKEN_BY_LINK.get(record.id)
            record.url = record._build_url(token) if token else False

    # ── Create ─────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        """Generate the token, store its hash, keep the token in context.

        The caller needs the token to build the URL, and the token is not
        stored — so it travels back through the context on the returned
        recordset, which is the only place it ever exists outside the
        caller's own variable.
        """
        tokens = []
        prepared = []
        for vals in vals_list:
            token = secrets.token_urlsafe(TOKEN_BYTES)
            tokens.append(token)
            # A COPY: mutating `vals` in place would leave the caller's
            # dict changed, and passing the original `vals_list` to super()
            # would lose every value set here — the classic "I built the
            # dict but sent the other one" bug. `prepared` is what is sent.
            new_vals = dict(vals)
            new_vals["token_hash"] = hash_token(token)
            if new_vals.get("password"):
                new_vals["password_hash"] = self._hash_password(
                    new_vals.pop("password"))
            else:
                new_vals.pop("password", None)
            prepared.append(new_vals)
        records = super().create(prepared)
        # The token travels back on the record, in memory only. A context
        # key would be lost on the first browse() — which is what the
        # controller does when it needs the URL after create() returns.
        for record, token in zip(records, tokens):
            _TOKEN_BY_LINK[record.id] = token
        # Bounded: the oldest entries go first. A worker that created more
        # than _TOKEN_CACHE_MAX links without reading them back is not a
        # case worth optimising for.
        while len(_TOKEN_BY_LINK) > _TOKEN_CACHE_MAX:
            _TOKEN_BY_LINK.pop(next(iter(_TOKEN_BY_LINK)))
        return records

    def write(self, vals):
        """Hash a new password; never store it in clear."""
        if "password" in vals:
            vals = dict(vals)
            password = vals.pop("password")
            vals["password_hash"] = (
                self._hash_password(password) if password else False
            )
        return super().write(vals)

    @api.model
    def _hash_password(self, password):
        """Hash with Odoo's own CryptContext, not a library imported here.

        ``res.users._crypt_context()`` is the one place Odoo decides which
        KDF and how many rounds; it reads ``password.hashing.rounds`` from
        the system parameters. Using it means a link password is hashed the
        same way a user password is, and a change of policy applies to both.
        """
        return self.env["res.users"]._crypt_context().hash(password)

    def _check_password(self, password):
        """Return True when ``password`` matches the stored hash."""
        self.ensure_one()
        if not self.password_hash:
            return True
        ctx = self.env["res.users"]._crypt_context()
        try:
            return ctx.verify(password or "", self.password_hash)
        except (ValueError, TypeError):
            # A malformed hash must refuse, not raise: the failure is a
            # wrong password from the visitor's point of view.
            return False

    def _build_url(self, token):
        self.ensure_one()
        base = self.get_base_url()
        return "%s/dms/link/%s" % (base.rstrip("/"), token)

    # ── Lookup ─────────────────────────────────────────────────────────

    @api.model
    def _find_by_token(self, token):
        """Return the link for ``token``, or an empty recordset.

        The lookup is a single indexed query on ``token_hash``. Expiry and
        revocation are checked AFTER the row is found, so the timing of
        "not found" and "found but expired" differ only by the work on a row
        that exists.

        The token is NEVER logged. A route that logs it writes a working
        credential into odoo.log for every probe.
        """
        if not token:
            return self.browse()
        return self.sudo().search(
            [("token_hash", "=", hash_token(token))], limit=1
        )

    def _is_usable(self):
        """True when the link may serve or accept right now."""
        self.ensure_one()
        if self.revoked_at:
            return False
        if self.expires_at and self.expires_at <= fields.Datetime.now():
            return False
        return True

    def _refusal_reason(self):
        """Why this link refuses, or None when it is usable."""
        self.ensure_one()
        if self.revoked_at:
            return "revoked"
        if self.expires_at and self.expires_at <= fields.Datetime.now():
            return "expired"
        return None

    # ── The cap ────────────────────────────────────────────────────────

    def _consume_download(self):
        """Reserve one download, or return False when the cap is reached.

        The row is locked with SELECT ... FOR UPDATE inside the request's
        transaction, so two simultaneous requests cannot both see
        ``download_count = max - 1`` and both pass. The second blocks on the
        lock and then sees the new count.
        """
        self.ensure_one()
        if not self.max_downloads:
            return True
        # A raw SELECT ... FOR UPDATE: the ORM has no row lock, and a plain
        # write() would read the count before the other transaction commits.
        #
        # The count is read in the SAME statement, not from the ORM cache:
        # after the lock is granted the cached download_count may be the
        # value this transaction read before the other one committed, which
        # is exactly the race the lock exists to close.
        self.env.cr.execute(
            """
            SELECT l.id,
                   (SELECT COUNT(*) FROM dms_public_link_access a
                     WHERE a.link_id = l.id AND a.outcome = 'ok')
              FROM dms_public_link l
             WHERE l.id = %s
               FOR UPDATE OF l
            """,
            (self.id,),
        )
        row = self.env.cr.fetchone()
        if not row:
            return False
        _link_id, current = row
        if current >= self.max_downloads:
            return False
        # The ORM cache is now stale by construction; drop it so the next
        # read recomputes from the row we just locked.
        self.invalidate_recordset(["download_count"])
        return True

    # ── Revocation ─────────────────────────────────────────────────────

    def action_revoke(self):
        """Invalidate the link immediately.

        No cache flush and no scheduled job: the next request reads
        ``revoked_at`` from the row it just fetched.
        """
        for record in self:
            if not record.revoked_at:
                record.write({"revoked_at": fields.Datetime.now()})
                _logger.info(
                    "dms_public_link: link %s revoked by user %s",
                    record.id, self.env.uid,
                )
        return True

    def unlink(self):
        """Deleting a link is a revocation that also forgets the row.

        The access log is NOT cascaded: it is ``ondelete='set null'`` toward
        the link, so the history survives and stays attributed to a deleted
        link.
        """
        for record in self:
            if not record.revoked_at:
                record.revoked_at = fields.Datetime.now()
        return super().unlink()

    # ── Rate limiting ──────────────────────────────────────────────────
    #
    # WHY THE DATABASE AND NOT MEMORY: Odoo runs several workers. A
    # per-process counter would let an attacker multiply the budget by the
    # worker count, which is the whole thing the limiter exists to prevent.
    # There is no redis or memcached in the stack, so the database is the
    # only place a counter can be shared between workers.
    #
    # THE COST IS A WRITE PER MISS, AND THAT IS ACCEPTED WITH EYES OPEN:
    # one row per (token_hash, address) per window, updated in place, not one
    # row per request. A burst from one address updates one row repeatedly; a
    # distributed burst is bounded by the number of distinct addresses, which
    # is exactly what the limiter is meant to detect. The rows are pruned by
    # the same cron that expires links.

    @api.model
    def _rate_limit_check(self, token_hash, address):
        """Return True when this (token, address) may try again.

        Counts FAILED attempts only. A successful download is not a guess and
        must not consume the budget — a shared link with a cap of 100 would
        otherwise lock out its own recipients after ten downloads.
        """
        window = fields.Datetime.now() - datetime.timedelta(
            minutes=RATE_LIMIT_WINDOW_MINUTES)
        attempt = self.env["dms.public.link.attempt"].sudo().search([
            ("token_hash", "=", token_hash),
            ("source_address", "=", address or ""),
            ("window_start", ">=", window),
        ], limit=1)
        if not attempt:
            return True
        return attempt.attempts < RATE_LIMIT_ATTEMPTS

    @api.model
    def _rate_limit_record_failure(self, token_hash, address):
        """Count one failed attempt for this (token, address).

        One row per window, incremented in place. The row is created on the
        first failure and re-used until the window passes.
        """
        window = fields.Datetime.now() - datetime.timedelta(
            minutes=RATE_LIMIT_WINDOW_MINUTES)
        Attempt = self.env["dms.public.link.attempt"].sudo()
        attempt = Attempt.search([
            ("token_hash", "=", token_hash),
            ("source_address", "=", address or ""),
            ("window_start", ">=", window),
        ], limit=1)
        if attempt:
            attempt.write({"attempts": attempt.attempts + 1})
            return attempt.attempts
        Attempt.create({
            "token_hash": token_hash,
            "source_address": address or "",
            "attempts": 1,
            "window_start": fields.Datetime.now(),
        })
        return 1

    @api.model
    def _cron_prune_attempts(self):
        """Drop rate-limit rows whose window has passed."""
        window = fields.Datetime.now() - datetime.timedelta(
            minutes=RATE_LIMIT_WINDOW_MINUTES)
        stale = self.env["dms.public.link.attempt"].sudo().search([
            ("window_start", "<", window),
        ])
        count = len(stale)
        stale.unlink()
        return count

    # ── Test helpers ───────────────────────────────────────────────────
    #
    # The access log is written by the controller, which needs an HTTP
    # request. These two helpers write the same rows without one, so the
    # model-level tests can exercise the count and the survival rules. They
    # are not called from production code.

    def _log_for_test(self, outcome):
        self.ensure_one()
        self.env["dms.public.link.access"].sudo().create({
            "link_id": self.id,
            "link_label": self.name,
            "resource_model": self.resource_model,
            "resource_id": self.resource_id,
            "resource_name": self.resource_name,
            "outcome": outcome,
        })
        return True

    def _log_ok_for_test(self):
        return self._log_for_test("ok")

    # ── The cron ───────────────────────────────────────────────────────

    @api.model
    def _cron_expire_links(self):
        """Expire links whose time has passed; delete files when asked.

        A file that is already gone is not an error. Someone may have deleted
        it by hand, or a previous run removed it and then failed before the
        link was marked. The cron skips a missing resource silently and still
        expires the link — a cron that crashes on the second run is a cron
        that stops expiring links.
        """
        now = fields.Datetime.now()
        expired = self.sudo().search([
            ("expires_at", "!=", False),
            ("expires_at", "<=", now),
            ("revoked_at", "=", False),
        ])
        deleted = 0
        for link in expired:
            if link.delete_file_on_expiry:
                deleted += link._delete_linked_file()
            link.write({"revoked_at": now})
            _logger.info(
                "dms_public_link: link %s expired%s",
                link.id,
                " (file deleted)" if link.delete_file_on_expiry else "",
            )
        return len(expired)

    def _delete_linked_file(self):
        """Remove the linked file through ``dms.file.unlink()``.

        Through unlink() and not around it: ``dms_trash`` overrides unlink()
        to archive with a retention, and a cron that called ``super().unlink()``
        directly would be a second delete path that bypasses retention. The
        whole point of dms_trash is that there is only one.

        Returns 1 when a file was removed, 0 when there was nothing to remove.
        """
        self.ensure_one()
        if self.resource_model != "dms.file" or not self.resource_id:
            return 0
        resource = self.env["dms.file"].sudo().browse(self.resource_id)
        if not resource.exists():
            _logger.info(
                "dms_public_link: link %s points at dms.file %s which is gone",
                self.id, self.resource_id,
            )
            return 0
        resource.unlink()
        return 1
