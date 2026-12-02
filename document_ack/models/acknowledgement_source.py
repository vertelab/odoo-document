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
import re

from odoo import _, api, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Whitespace inside a version marker is not meaningful. The Riksdagen payload
# has been seen with a trailing space in rss_subtitel; without normalisation a
# trimmed and an untrimmed copy of the same marker compare unequal and every
# acknowledgement goes stale on the next sync.
_WHITESPACE = re.compile(r"\s+")


def normalize_version(value):
    """Collapse whitespace so two spellings of the same marker compare equal."""
    if not value:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()


class AcknowledgementSource(models.AbstractModel):
    """A document that can report its own version marker.

    This is the whole contract. A model becomes acknowledgeable by
    implementing _ack_version_label(); everything else — staleness, coverage,
    the record itself — is handled here.

    The base implementation refuses, so a model that is not a source cannot be
    acknowledged by accident.
    """

    _name = "document.acknowledgement.source"
    _description = "Document that can be acknowledged"

    def _ack_version_label(self):
        """Return the human-readable version marker, or False.

        False means "this document has no version", which makes it
        unacknowledgeable — a record that cannot answer "which version" is not
        evidence.
        """
        return False

    def _ack_version_detail(self):
        """Return a finer-grained trace, or False.

        Used for the revision counter on contracts, which is too sensitive to
        compare on: every write() bumps it, including a typo fix in a
        description. Stored, never compared.
        """
        return False

    def _ack_display_name(self):
        """Return the name to copy onto the acknowledgement."""
        self.ensure_one()
        return self.display_name

    # ── Helpers used by document.acknowledgement ──────────────────────

    @api.model
    def _ack_is_source(self, res_model):
        """True when res_model implements the acknowledgement contract.

        Uses the registry class rather than env.get(): env.get() returns an
        empty recordset both for an unknown model and for a known one, so it
        cannot be used as a truth test.
        """
        if not res_model:
            return False
        if res_model not in self.env or res_model == self._name:
            return False
        return hasattr(self.env[res_model], "_ack_version_label")

    @api.model
    def _ack_current_version(self, res_model, res_id):
        """Current version marker for one document, normalised."""
        if not res_id or not self._ack_is_source(res_model):
            return ""
        record = self.env[res_model].browse(res_id).exists()
        if not record:
            return ""
        return normalize_version(record._ack_version_label())

    @api.model
    def _ack_source_models(self):
        """De modeller som implementerar kvitteringskontraktet.

        Frågar registret i stället för att hålla en lista: en modul som inte
        är installerad ska inte erbjudas, och en ny källa ska dyka upp utan
        att den här filen ändras.
        """
        models = []
        for model_name in sorted(self.env.registry):
            model = self.env.get(model_name)
            if model is None or model_name == self._name:
                continue
            if not hasattr(model, "_ack_version_label"):
                continue
            models.append(model_name)
        return models

    @api.model
    def _ack_validate_source(self, res_model, res_id):
        """Raise unless this is a source record that can be acknowledged."""
        if not self._ack_is_source(res_model):
            raise ValidationError(_(
                "%(model)s is not a document that can be acknowledged. "
                "A model becomes acknowledgeable by implementing "
                "document.acknowledgement.source.",
                model=res_model or _("(no model)"),
            ))
        record = self.env[res_model].browse(res_id).exists()
        if not record:
            raise ValidationError(_(
                "The document to acknowledge no longer exists."))
        if not normalize_version(record._ack_version_label()):
            raise ValidationError(_(
                "%(document)s reports no version, so a reading cannot be "
                "recorded against it. A tick that cannot say which version "
                "was read is not evidence.",
                document=record.display_name,
            ))
        return record
