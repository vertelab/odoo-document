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

from odoo import api, fields, models


class DocumentPage(models.Model):
    """A wiki page is an acknowledgeable document.

    The version marker is the page's history HEAD: the id and date of the
    latest revision. A routine that is edited therefore goes stale on its own,
    the same way an amended law does — the person has read a version, and the
    version in force is a different one.

    This follows document_law's implementation deliberately, down to the field
    names, so the two behave identically from the form: role tags, the send
    button, the two counters and the smart button are the same.
    """

    _name = "document.page"
    _inherit = ["document.page", "document.acknowledgement.source"]

    ack_required_role_ids = fields.Many2many(
        "document.ack.role", string="Must be known by",
        help="The staff groups that have to be informed of this page. Drives "
             "the coverage query: everyone in these groups should have a "
             "current acknowledgement.",
    )
    # Reference kan inte vara inverse för en One2many — fältet lagrar
    # "model,id" som en sträng, och ORM:en kräver en kolumn som pekar tillbaka.
    # En compute med search gör samma sak och tål att målet raderas.
    acknowledgement_ids = fields.One2many(
        "document.acknowledgement", string="Acknowledgements",
        compute="_compute_acknowledgement_ids",
        search="_search_acknowledgement_ids",
    )

    def _compute_acknowledgement_ids(self):
        for rec in self:
            rec.acknowledgement_ids = self.env["document.acknowledgement"].search([
                ("source", "=", "document.page,%s" % rec.id),
            ])

    def _search_acknowledgement_ids(self, operator, value):
        """Filter pages on their acknowledgements.

        ⚠ The domain returned here is evaluated against **document.page**, not
        against document.acknowledgement. Returning
        `[('source', '=', ...)]` looks right and is wrong: document.page has
        no `source` field, and Odoo raises "Invalid field
        document.page.source in leaf".

        document_law carries the same bug — its
        `_search_acknowledgement_ids` returns a domain on `source` from a
        method on document.law. It has not surfaced there because nothing
        writes `acknowledgement_ids` through the ORM; here it surfaces on the
        first `write()` of the role field, because the write machinery
        resolves the field's search method to invalidate caches.

        So: resolve the matching acknowledgements first, then return the page
        ids they point at.
        """
        if operator not in ("=", "!=", "in", "not in"):
            raise ValueError(
                "acknowledgement_ids supports =, !=, in and not in only")

        if operator in ("in", "not in"):
            ack_ids = list(value or [])
        else:
            ack_ids = [value] if value else []

        acks = self.env["document.acknowledgement"].browse(ack_ids).exists()
        page_ids = set()
        for ack in acks:
            if not ack.source or ack.source._name != "document.page":
                continue
            page_ids.add(ack.source.id)

        if operator in ("=", "in"):
            return [("id", "in", sorted(page_ids))]
        return [("id", "not in", sorted(page_ids))]

    # ── Två tal, inte ett ─────────────────────────────────────────────
    #
    # "Utskickade" är hur många som ska kvittera: personerna i de roller som
    # krävs. "Kvitterade" är hur många som faktiskt läst gällande version.
    # Skillnaden är det som ska åtgärdas — ett enda antal säger ingenting om
    # huruvida det är bra eller dåligt.

    acknowledgement_expected_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        search="_search_acknowledgement_expected_count",
        help="Personer i de roller som krävs för den här sidan.",
    )
    acknowledgement_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        search="_search_acknowledgement_count",
        help="Antal kvitteringar, alla versioner.",
    )
    acknowledgement_current_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        search="_search_acknowledgement_current_count",
        help="Personer som kvitterat den version som gäller nu.",
    )
    acknowledgement_stale_count = fields.Integer(
        compute="_compute_acknowledgement_stats",
        search="_search_acknowledgement_stale_count",
    )

    # ── Sökning på räknarna ───────────────────────────────────────────
    #
    # Ett compute utan search kan inte stå i en filterdomän — Odoo kastar
    # "Unsearchable field" när vyn valideras. En search-metod får inte veta
    # vilket fält som efterfrågas, så det måste vara en metod per fält; en
    # delad metod kan inte avgöra vilket av de fyra talen som avses.
    #
    # Räkningen görs över modellen och returnerar id:n. Det är billigt nog:
    # sidorna är få och räkningen är en search per sida. `self` får inte
    # användas som utgångspunkt — den är redan filtrerad av domänen som byggs,
    # och då svarar frågan på sig själv.

    def _search_acknowledgement_counter(self, field_name, operator, value):
        def compare(actual):
            return {
                "=": actual == value,
                "!=": actual != value,
                ">": actual > value,
                ">=": actual >= value,
                "<": actual < value,
                "<=": actual <= value,
            }[operator]

        matching = []
        for rec in self.with_context(active_test=False).search([]):
            if compare(rec[field_name]):
                matching.append(rec.id)
        return [("id", "in", matching)]

    def _search_acknowledgement_expected_count(self, operator, value):
        return self._search_acknowledgement_counter(
            "acknowledgement_expected_count", operator, value)

    def _search_acknowledgement_count(self, operator, value):
        return self._search_acknowledgement_counter(
            "acknowledgement_count", operator, value)

    def _search_acknowledgement_current_count(self, operator, value):
        return self._search_acknowledgement_counter(
            "acknowledgement_current_count", operator, value)

    def _search_acknowledgement_stale_count(self, operator, value):
        return self._search_acknowledgement_counter(
            "acknowledgement_stale_count", operator, value)

    def _ack_version_label(self):
        """Page revision marker, e.g. 'rev 7 (2026-11-30 14:12)'.

        False when the page has no history yet. document_ack then refuses the
        acknowledgement, which is correct: a reading cannot be recorded
        against a document that cannot say which version was read.
        """
        self.ensure_one()
        head = self.history_head
        if not head:
            return False
        stamp = head.create_date.strftime("%Y-%m-%d %H:%M") \
            if head.create_date else ""
        return "rev %s (%s)" % (head.id, stamp) if stamp else "rev %s" % head.id

    def _ack_version_detail(self):
        """The history id alone — stored for the trail, never compared.

        A page's summary is editable without creating history, so the summary
        is not a version marker. The id is: a new revision means a new row.
        """
        self.ensure_one()
        return str(self.history_head.id) if self.history_head else False

    @api.depends(
        "acknowledgement_ids", "acknowledgement_ids.is_stale",
        "ack_required_role_ids", "history_head",
    )
    def _compute_acknowledgement_stats(self):
        for rec in self:
            rec.acknowledgement_count = len(rec.acknowledgement_ids)
            rec.acknowledgement_stale_count = len(
                rec.acknowledgement_ids.filtered("is_stale")
            )
            coverage = rec._acknowledgement_coverage()
            rec.acknowledgement_expected_count = len(coverage["required"])
            rec.acknowledgement_current_count = len(coverage["ok"])

    def action_view_acknowledgements(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "document.acknowledgement",
            "view_mode": "list,form",
            "domain": [("source", "=", "document.page,%s" % self.id)],
            "context": {
                "default_source": "document.page,%s" % self.id,
            },
        }

    def action_send_acknowledgements(self):
        """Skicka ut kvitteringar till alla i de roller som krävs.

        Idempotent: en post skapas bara om personen inte redan har en för den
        här sidan. Att köra igen gör ingenting — vilket är hela poängen,
        eftersom knappen kommer att tryckas på av misstag och av flera.

        Poster skapas som "pending" utan version: ingen har läst något än, och
        en version kopierad nu vore ett påstående om en läsning som inte skett.
        """
        self.ensure_one()
        if not self.ack_required_role_ids:
            return False
        if not self._ack_version_label():
            return False

        employees = self.env["document.ack.role"]._employees_for_roles(
            self.ack_required_role_ids, self.company_id)
        if not employees:
            return False

        existing = self.acknowledgement_ids.mapped("employee_id")
        to_create = employees - existing
        if not to_create:
            # ⚠ Inte `return False`. En falsk retur gör att knappen inte gör
            # någonting alls — och de cachade räknarna står kvar som de var.
            # Ett meddelande plus en omladdning gör att användaren ser det
            # faktiska läget i stället för att tro att knappen är trasig.
            return self._ack_reload_action(
                "Alla i rollerna har redan en kvittering.")

        self.env["document.acknowledgement"].create([{
            "employee_id": employee.id,
            "source": "document.page,%s" % self.id,
            "state": "pending",
        } for employee in to_create])

        # ⚠ Returnera en reload, inte True. acknowledgement_ids är ett
        # icke-lagrat compute, så de fyra räknarna på formuläret sitter i
        # cachen från före create() — knappen skapade 29 poster och rutan
        # visade fortfarande "0 av 29" tills användaren laddade om manuellt.
        # En klientåtgärd som laddar om vyn gör samma sak, automatiskt.
        return self._ack_reload_action(
            "%s kvitteringar utskickade." % len(to_create))

    def _ack_reload_action(self, message=False):
        """Ladda om formuläret efter en åtgärd som ändrade räknarna."""
        if message:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": "Kvitteringar",
                    "message": message,
                    "type": "success",
                    "sticky": False,
                    "next": {"type": "ir.actions.client", "tag": "soft_reload"},
                },
            }
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_acknowledge_for_employee(self):
        """Open a prefilled acknowledgement form for this page."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Ny kvittering",
            "res_model": "document.acknowledgement",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_source": "document.page,%s" % self.id,
            },
        }

    def _acknowledgement_coverage(self):
        """Who is missing a current acknowledgement for this page.

        Returns missing / stale / ok split, so the answer to "who has not been
        informed" is a list, not a number.
        """
        self.ensure_one()
        employees = self.env["document.ack.role"]._employees_for_roles(
            self.ack_required_role_ids, self.company_id)

        current = self._ack_version_label()
        by_employee = {}
        for ack in self.acknowledgement_ids:
            by_employee.setdefault(ack.employee_id.id, []).append(ack)

        missing = self.env["hr.employee"]
        stale = self.env["hr.employee"]
        ok = self.env["hr.employee"]
        for employee in employees:
            own = by_employee.get(employee.id, [])
            done = [a for a in own if a.state == "done"]
            if not done:
                missing |= employee
            elif any(a.version == current for a in done):
                ok |= employee
            else:
                stale |= employee
        return {
            "missing": missing,
            "stale": stale,
            "ok": ok,
            "required": employees,
        }
