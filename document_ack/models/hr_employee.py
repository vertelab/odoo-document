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


class HrJob(models.Model):
    """The roles a position carries.

    This is where the automation starts: a job is a role in the business, and
    a person's job is already on the employee record. Putting the roles here
    means nobody has to tick six boxes per employee — they tick them once per
    position.
    """

    _inherit = "hr.job"

    ack_role_ids = fields.Many2many(
        "document.ack.role", string="Document roles",
        help="The staff groups this position belongs to. Employees in the "
             "position inherit them, unless they have their own.",
    )


class HrEmployee(models.Model):
    """Which acknowledgement groups this person belongs to."""

    _inherit = "hr.employee"

    # ── Roller ────────────────────────────────────────────────────────
    #
    # Ett fält, inte tre. Rollerna kommer från befattningen och följer med när
    # den ändras — utom för den som fått en egen tilldelning, som då behåller
    # den. Kryssrutan är det som skiljer fallen åt: utan den skulle en
    # befattningsändring skriva över en manuell tilldelning utan att någon bad
    # om det.
    #
    # Tidigare fanns ack_inherited_role_ids och ack_effective_role_ids som
    # separata compute-fält. De visade samma sak som det här fältet redan
    # innehåller, och tvingade användaren att förstå skillnaden mellan "ärvd",
    # "egen" och "gällande" för att veta var hon skulle klicka.

    ack_role_ids = fields.Many2many(
        "document.ack.role", string="Document roles",
        compute="_compute_ack_role_ids", store=True, readonly=False,
        help="The staff groups this person belongs to. Filled from the job "
             "unless overridden.",
    )
    ack_role_manual = fields.Boolean(
        string="Egen tilldelning",
        help="Tick to keep these roles when the job changes. Without it the "
             "roles follow the job.",
    )
    acknowledgement_ids = fields.One2many(
        "document.acknowledgement", "employee_id",
        string="Document acknowledgements",
    )
    # Tre tal, tre betydelser:
    #
    #   ack_total_count   dokument som kräver den här personens kvittering
    #   ack_due_count     av dem: ännu inte kvitterade
    #   ack_stale_count   kvitterade, men lagen har ändrats sedan

    ack_total_count = fields.Integer(
        compute="_compute_ack_counts", string="Dokument",
        help="Dokument som kräver den här personens kvittering.",
    )
    ack_due_count = fields.Integer(
        compute="_compute_ack_counts", string="Okvitterade",
        help="Dokument som skickats ut men ännu inte kvitterats.",
    )
    ack_stale_count = fields.Integer(
        compute="_compute_ack_counts", string="Utgångna",
        help="Kvitterade dokument där lagen ändrats sedan dess.",
    )

    @api.depends("job_id.ack_role_ids", "ack_role_manual")
    def _compute_ack_role_ids(self):
        """Follow the job, unless this person has been given roles by hand."""
        for employee in self:
            if employee.ack_role_manual:
                continue
            employee.ack_role_ids = employee.job_id.ack_role_ids

    def _requires_document(self, law):
        """Om den här personen omfattas av lagens rollkrav.

        all_staff betyder all personal — en person utan tilldelade roller
        omfattas ändå. Det är därför kravet inte kan läsas som en snitt mellan
        två mängder.
        """
        self.ensure_one()
        required = law.ack_required_role_ids
        if not required:
            return False
        all_staff = self.env["document.ack.role"]._all_staff_role()
        if all_staff and all_staff in required:
            return True
        return bool(self.ack_role_ids & required)

    def _ack_required_sources(self):
        """De dokument personens roller kräver en kvittering för.

        ⚠ Frågar registret, inte en hårdkodad modell. Den första versionen
        skrev `self.env["document.law"]` på fyra ställen, vilket gjorde
        knappen till en KeyError i varje installation utan document_law —
        inklusive en som bara har document_ack_page. En kvitteringsmodul som
        bara fungerar med en specifik källdokumenttyp är inte en
        kvitteringsmodul.

        Returnerar (modell, id)-par, inte en recordset: en recordset kan inte
        spänna över flera modeller, och `document.page(2) | document.law(3)`
        kastar "inconsistent models". Reference-fältet lagrar just det paret,
        så det är rätt form hela vägen.

        Urvalet är detsamma som räknarna visar: en källa vars
        `ack_required_role_ids` omfattar personen. Modeller utan det fältet
        hoppas över — de kan inte uttrycka ett rollkrav.
        """
        self.ensure_one()
        Source = self.env["document.acknowledgement.source"]
        required = []
        for model_name in Source._ack_source_models():
            model = self.env[model_name]
            if "ack_required_role_ids" not in model._fields:
                continue
            domain = [("ack_required_role_ids", "!=", False)]
            # document.law har en bedömning som avgör om lagen är relevant.
            # Utan filtret skapas kvitteringar för lagar ingen bedömt.
            if "assessment" in model._fields:
                domain.append(("assessment", "=", "relevant"))
            for record in model.search(domain).filtered(
                    lambda rec: self._requires_document(rec)):
                required.append((record._name, record.id))
        return required

    @api.depends("acknowledgement_ids", "acknowledgement_ids.is_stale",
                 "acknowledgement_ids.state")
    def _compute_ack_counts(self):
        """The three figures the smart button shows.

        Sent-out records count as documents the person owes a reading for;
        completed ones count as done unless the document moved on. A record
        that is only sent has no version, so it can never be stale — is_stale
        is false for it by construction.
        """
        for employee in self:
            acks = employee.acknowledgement_ids
            employee.ack_total_count = len(acks)
            employee.ack_due_count = len(
                acks.filtered(lambda a: a.state == "pending"))
            employee.ack_stale_count = len(
                acks.filtered(lambda a: a.state == "done" and a.is_stale))

    # ── Smart buttons ─────────────────────────────────────────────────
    #
    # Each opens the acknowledgement list filtered to what the number counts.
    # The due list has no records yet, so it opens the form prefilled with the
    # person and the role-derived documents are left for the user to pick —
    # an empty list would be a dead end.

    def _ack_action(self, name, domain):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "document.acknowledgement",
            "view_mode": "list,form",
            "domain": domain,
            "context": {"default_employee_id": self.id},
        }

    def action_open_acknowledgements(self):
        self.ensure_one()
        return self._ack_action(
            "Kvitteringar — %s" % self.name,
            [("employee_id", "=", self.id)],
        )

    def action_open_acknowledgements_stale(self):
        self.ensure_one()
        return self._ack_action(
            "Utgångna — %s" % self.name,
            [("employee_id", "=", self.id),
             ("state", "=", "done"),
             ("is_stale", "=", True)],
        )

    def action_open_acknowledgements_due(self):
        """The records that have been sent out and not yet completed.

        Now a list of acknowledgements, not of laws: since a record exists
        from the moment it is sent, the outstanding ones can be listed
        directly instead of being derived from what is missing.
        """
        self.ensure_one()
        return self._ack_action(
            "Okvitterade — %s" % self.name,
            [("employee_id", "=", self.id), ("state", "=", "pending")],
        )


    def action_create_acknowledgements(self):
        """Skapa kvitteringar för de dokument personens roller kräver.

        Idempotent: en post skapas bara om personen inte redan har en för
        dokumentet, oavsett version. Att köra igen gör ingenting, vilket är
        hela poängen — knappen trycks på av misstag och av flera.

        Källorna frågas ur registret (se _ack_required_sources), inte ur en
        hårdkodad modell. Den första versionen band knappen till
        document.law och kastade KeyError i varje installation utan den.
        """
        Ack = self.env["document.acknowledgement"]
        created = 0

        for employee in self:
            # Rollerna kan ha ändrats av ett befattningsbyte i samma
            # transaktion. Utan detta läser knappen den gamla rollistan och
            # rapporterar "allt redan kvitterat" trots att nya dokument
            # tillkommit — vilket är precis situationen knappen finns för.
            employee.invalidate_recordset(
                ["ack_role_ids", "acknowledgement_ids"])
            if not employee.ack_role_ids:
                continue

            required = employee._ack_required_sources()

            # mapped() kan inte följa ett Reference-fält — det är ingen
            # relation i ORM:ens mening. Nyckeln måste vara (modell, id),
            # inte bara id: en lag och en sida kan ha samma id.
            already = {
                (a.source._name, a.source.id)
                for a in employee.acknowledgement_ids
                if a.source
            }
            missing = [
                pair for pair in required if pair not in already]
            if not missing:
                continue

            Ack.create([{
                "employee_id": employee.id,
                "source": "%s,%s" % pair,
                "state": "pending",
            } for pair in missing])
            created += len(missing)

        if created:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": "Kvitteringar skapade",
                    "message": "%s nya poster." % created,
                    "type": "success",
                    "sticky": False,
                },
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Inget att skapa",
                "message": "Alla dokument personen omfattas av har redan en "
                           "kvittering.",
                "type": "info",
                "sticky": False,
            },
        }


class ResUsers(models.Model):
    """The same acknowledgement counts, for My Profile.

    My Profile is res.users, not hr.employee — a person editing their own
    details is a user, and the employee record is reached through
    employee_ids. The counts are delegated rather than recomputed: there is
    one definition of what is outstanding, and it lives on the employee.
    """

    _inherit = "res.users"

    ack_employee_id = fields.Many2one(
        "hr.employee", string="Anställd", compute="_compute_ack_employee_id",
        help="The employee record behind this user, if there is one.",
    )
    ack_total_count = fields.Integer(compute="_compute_ack_counts")
    ack_due_count = fields.Integer(compute="_compute_ack_counts")
    ack_stale_count = fields.Integer(compute="_compute_ack_counts")

    def _compute_ack_employee_id(self):
        for user in self:
            user.ack_employee_id = user.employee_ids[:1]

    @api.depends("ack_employee_id",
                 "ack_employee_id.ack_total_count",
                 "ack_employee_id.ack_due_count",
                 "ack_employee_id.ack_stale_count")
    def _compute_ack_counts(self):
        for user in self:
            employee = user.ack_employee_id
            user.ack_total_count = employee.ack_total_count if employee else 0
            user.ack_due_count = employee.ack_due_count if employee else 0
            user.ack_stale_count = employee.ack_stale_count if employee else 0

    def action_open_own_acknowledgements(self):
        """Open the user's own acknowledgements.

        A user without an employee record has none — the button is hidden in
        that case, so this is only reached when there is something to show.
        """
        self.ensure_one()
        return self.ack_employee_id.action_open_acknowledgements()

    # ── Skapa kvitteringar ────────────────────────────────────────────
    #
    # Knappen under personalgrupperna. Skapar poster för de dokument
    # personens roller kräver — samma urval som ack_due_count räknar.
    #
    # Idempotent: en post skapas bara om personen inte redan har en för
    # dokumentet, oavsett version. Att köra igen gör ingenting, vilket är
    # hela poängen — knappen trycks på av misstag och av flera.
