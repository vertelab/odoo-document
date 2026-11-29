# -*- coding: utf-8 -*-
##############################################################################
#
#    Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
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

import logging

from odoo import _, api, fields, models

from .acknowledgement_source import normalize_version

_logger = logging.getLogger(__name__)


class DocumentAcknowledgement(models.Model):
    """One person has been informed of one version of one document.

    Deliberately not a boolean on the employee, and deliberately no approval
    state. A tick carries no version, so it cannot answer whether the person
    knows the document as it stands today. An approval state would turn this
    into a workflow engine, and base_tier_validation already is one.
    """

    _name = "document.acknowledgement"
    _description = "Document acknowledgement"
    _order = "acknowledged_on desc, id desc"
    _inherit = ["mail.thread"]

    name = fields.Char(compute="_compute_name", store=True)

    # ── Who ───────────────────────────────────────────────────────────
    #
    # hr.employee, not res.users: an account outlives the employment it
    # belongs to, an acknowledgement should not.

    employee_id = fields.Many2one(
        "hr.employee", string="Employee", required=True, ondelete="cascade",
        index=True,
    )
    department_id = fields.Many2one(
        related="employee_id.department_id", store=True, readonly=True,
    )
    company_id = fields.Many2one(
        related="employee_id.company_id", store=True, readonly=True,
    )

    # ── What ──────────────────────────────────────────────────────────
    #
    # res_model/res_id rather than a foreign key per document type. The number
    # of types grows; a column per type needs a new nullable field and a new
    # CHECK constraint every time. Same pattern as ir.attachment.

    res_model = fields.Char(
        string="Document type", required=True, index=True,
        help="Technical model of the acknowledged document.",
    )
    res_id = fields.Integer(
        string="Document", required=True, index=True,
    )
    res_name = fields.Char(
        string="Document name", required=True,
        help="Copied at creation so the record stays readable if the "
             "document is later deleted.",
    )
    source_exists = fields.Boolean(
        compute="_compute_source_exists", search="_search_source_exists",
        help="False when the referenced document no longer exists.",
    )
    # ── Which version ─────────────────────────────────────────────────

    version = fields.Char(
        string="Version read", required=True,
        help="The marker the document reported when it was read. Copied, "
             "not referenced — that is what makes it comparable later when "
             "the document moves on.",
    )
    version_detail = fields.Char(
        help="Finer-grained trace where one exists (a revision counter, for "
             "example). Stored for the audit trail, never compared — it "
             "moves on every write.",
    )
    current_version = fields.Char(
        compute="_compute_is_stale", string="Version in force",
        help="What the document reports now.",
    )
    is_stale = fields.Boolean(
        compute="_compute_is_stale", search="_search_is_stale",
        help="The document has moved on since this was read. Not stored: the "
             "marker lives on another model and cannot be depended on, so it "
             "is evaluated on read.",
    )

    # ── When and how ──────────────────────────────────────────────────

    acknowledged_on = fields.Date(
        required=True, default=fields.Date.context_today, index=True,
    )
    role_ids = fields.Many2many(
        "document.ack.role", string="Roles",
        help="Which staff groups this acknowledgement covers for this person.",
    )
    method = fields.Selection(
        selection=[
            ("briefing", "Genomgång på plats"),
            ("e_learning", "E-learning / prov"),
            ("self_study", "Egen inläsning"),
            ("external", "Extern utbildning"),
        ],
        default="briefing", required=True,
    )
    evidence = fields.Char(
        help="Provresultat, intyg, deltagarlista — det som styrker att "
             "genomgången ägt rum.",
    )
    attachment_ids = fields.Many2many(
        "ir.attachment", string="Attachments",
        help="Deltagarlista, provresultat, signerad kvittering.",
    )
    note = fields.Text()

    resume_line_id = fields.Many2one(
        "hr.resume.line", string="CV line", readonly=True,
        help="Set when the acknowledgement was also written to the CV.",
    )

    _sql_constraints = [
        (
            "employee_document_version_uniq",
            "UNIQUE(employee_id, res_model, res_id, version)",
            "Den här personen har redan kvitterat exakt den här versionen.",
        ),
    ]

    # ── Computes ──────────────────────────────────────────────────────

    @api.depends("employee_id", "res_model", "res_id", "res_name", "version")
    def _compute_name(self):
        for rec in self:
            label = rec.res_name or ""
            if rec.version:
                label = "%s (%s)" % (label, rec.version)
            rec.name = "%s — %s" % (rec.employee_id.name or "", label)

    @api.depends("res_model", "res_id", "version")
    def _compute_is_stale(self):
        source_model = self.env["document.acknowledgement.source"]
        for rec in self:
            current = source_model._ack_current_version(
                rec.res_model, rec.res_id)
            rec.current_version = current
            rec.is_stale = bool(
                current
                and rec.version
                and normalize_version(rec.version) != current
            )

    def _search_is_stale(self, operator, value):
        """Filter on staleness.

        The version marker lives on another model, so a stored compute would
        never be invalidated when the document is amended. The flag is instead
        evaluated here, against the ids that currently compare unequal.
        """
        if operator not in ("=", "!="):
            raise ValueError("is_stale supports = and != only")
        want_stale = (operator == "=") == bool(value)

        source_model = self.env["document.acknowledgement.source"]
        stale_ids = []
        # Explicit empty domain: `self` is already filtered by the domain being
        # built, so searching it would answer the question with itself.
        for rec in self.with_context(active_test=False).search([]):
            current = source_model._ack_current_version(
                rec.res_model, rec.res_id)
            if current and rec.version and normalize_version(rec.version) != current:
                stale_ids.append(rec.id)

        if want_stale:
            return [("id", "in", stale_ids)]
        return [("id", "not in", stale_ids)]
    @api.depends("res_model", "res_id")
    def _compute_source_exists(self):
        for rec in self:
            if not rec.res_model or not rec.res_id:
                rec.source_exists = False
                continue
            # env.get() returns an empty recordset both for an unknown model
            # and for a known one, so it cannot be a truth test. The `in`
            # operator on env is the membership test for registered models.
            rec.source_exists = bool(
                rec.res_model in self.env
                and self.env[rec.res_model].browse(rec.res_id).exists()
            )

    def _search_source_exists(self, operator, value):
        """Filter on whether the referenced document still exists.

        Iterate with an explicit empty domain on a clean recordset: `self`
        arrives already filtered by the domain being built, so searching it
        would answer the question with itself.
        """
        if operator not in ("=", "!="):
            raise ValueError("source_exists supports = and != only")
        want_existing = (operator == "=") == bool(value)

        existing_ids = []
        for rec in self.with_context(active_test=False).search([]):
            if rec.res_model and rec.res_id \
                    and self.env[rec.res_model].browse(rec.res_id).exists():
                existing_ids.append(rec.id)

        if want_existing:
            return [("id", "in", existing_ids)]
        return [("id", "not in", existing_ids)]

    # ── Create / write ────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        source_model = self.env["document.acknowledgement.source"]
        for vals in vals_list:
            res_model = vals.get("res_model")
            res_id = vals.get("res_id")
            record = source_model._ack_validate_source(res_model, res_id)
            # Always take the marker from the document, never from the
            # payload: an acknowledgement of "the version I was told" is worth
            # nothing.
            vals["version"] = normalize_version(record._ack_version_label())
            # _ack_display_name lives on the abstract source model; a plain
            # document may implement only _ack_version_label, so fall back.
            ack_name = getattr(record, "_ack_display_name", None)
            vals.setdefault(
                "res_name",
                ack_name() if ack_name else record.display_name,
            )
            detail_fn = getattr(record, "_ack_version_detail", None)
            detail = detail_fn() if detail_fn else False
            if detail and not vals.get("version_detail"):
                vals["version_detail"] = detail
        records = super().create(vals_list)
        for rec in records:
            rec._mirror_to_resume_line()
        return records

    def write(self, vals):
        # The version is evidence of what was read; it is not editable. A
        # correction means a new acknowledgement, which is also what the
        # unique constraint enforces.
        if "version" in vals:
            for rec in self:
                if normalize_version(vals["version"]) != rec.version:
                    raise ValueError(_(
                        "The version that was read cannot be changed. "
                        "Record a new acknowledgement instead."))
        return super().write(vals)

    # ── CV mirroring ──────────────────────────────────────────────────

    def _mirror_to_resume_line(self):
        """Write the acknowledgement to the employee's CV, where that exists.

        hr_skills may not be installed; every step is guarded so the module
        works with hr alone.
        """
        if "hr.resume.line" not in self.env:
            return
        line_type = self.env["hr.resume.line.type"].search(
            [("name", "ilike", "certification")], limit=1
        )
        for rec in self:
            if rec.resume_line_id or not rec.employee_id:
                continue
            try:
                rec.resume_line_id = self.env["hr.resume.line"].create({
                    "employee_id": rec.employee_id.id,
                    "name": "Läst: %s" % rec.res_name,
                    "date_start": rec.acknowledged_on,
                    "line_type_id": line_type.id if line_type else False,
                    "description": rec.note or "",
                }).id
            except Exception as error:  # noqa: BLE001 - hr_skills is optional
                _logger.warning(
                    "document_ack: could not mirror to CV for %s: %s",
                    rec.employee_id.name, error)

    # ── Actions ───────────────────────────────────────────────────────

    def action_refresh_to_current(self):
        """Record a fresh acknowledgement of the version now in force."""
        source_model = self.env["document.acknowledgement.source"]
        for rec in self:
            current = source_model._ack_current_version(
                rec.res_model, rec.res_id)
            if not current or current == normalize_version(rec.version):
                continue
            self.create({
                "employee_id": rec.employee_id.id,
                "res_model": rec.res_model,
                "res_id": rec.res_id,
                "role_ids": [(6, 0, rec.role_ids.ids)],
                "method": rec.method,
                "acknowledged_on": fields.Date.context_today(self),
                "note": _("Uppdaterad efter ändring (tidigare: %s)") % rec.version,
            })
        return True
