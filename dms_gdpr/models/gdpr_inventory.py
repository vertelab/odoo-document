# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Management Solution
#    Copyright (C) 2022- Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
##############################################################################
"""The GDPR inventory as a document-bearing record.

The bridge itself is three declarations: the mixin, the storage xmlid and the
access mode. Everything else — the directory, ``doc_count``, the action that
opens the files — comes from ``dms.record.mixin``.

What this module adds on top is the GDPR-specific part: filed documents carry
their document type as a tag, and the inventory's retention can see them.
"""

import base64
import logging

from odoo import models

_logger = logging.getLogger(__name__)

#: Document types a filed document can carry, as the xmlids of the ``dms.tag``
#: records created in ``data/gdpr_inventory_data.xml``. A tag rather than a
#: field on ``dms.file``: the type is searchable and can be added without a
#: module change, and ``dms.file`` stays domain-neutral for the other bridges.
#: Matched on xmlid, not on name, so a customer may rename the tag.
DOCUMENT_TYPES = {
    "pub": "dms_gdpr.dms_tag_gdpr_pub",
    "dpia": "dms_gdpr.dms_tag_gdpr_dpia",
    "policy": "dms_gdpr.dms_tag_gdpr_policy",
    "register": "dms_gdpr.dms_tag_gdpr_register",
}


class GdprInventory(models.Model):
    _name = "gdpr.inventory"
    _inherit = ["gdpr.inventory", "dms.record.mixin"]

    _dms_storage_xmlid = "dms_gdpr.gdpr_inventory_dms_storage"
    _dms_access_mode = "inherit"

    # ------------------------------------------------------------------
    # Filing
    # ------------------------------------------------------------------
    def _get_document_tag(self, kind):
        """Return the ``dms.tag`` for a document type key of ``DOCUMENT_TYPES``."""
        self.ensure_one()
        xmlid = DOCUMENT_TYPES.get(kind)
        if not xmlid:
            raise ValueError(
                "Unknown GDPR document type %r; expected one of %s."
                % (kind, ", ".join(sorted(DOCUMENT_TYPES)))
            )
        return self.env.ref(xmlid)

    def _file_document(self, kind, content, name, record=None):
        """File a document against this inventory, or against one of its records.

        ``dms.file.res_model`` and ``res_id`` are *related* to the directory:
        a file can never point at a different record than its directory does.
        So a document about one data subject needs a directory of its own,
        nested under the inventory's — the same shape ``dms_record`` gives
        every other bridged model.

        Without ``record`` the document describes the processing as a whole
        (a processing agreement, a policy, the Article 30 register) and lands
        in the inventory's own directory.
        """
        self.ensure_one()
        if record is None:
            directory = self._dms_ensure_directory()
        else:
            directory = self._ensure_record_directory(record)
        return self.env["dms.file"].create(
            {
                "name": name,
                "directory_id": directory.id,
                "content": base64.b64encode(content),
                "tag_ids": [(6, 0, self._get_document_tag(kind).ids)],
            }
        )

    def _ensure_record_directory(self, record):
        """Return the directory for one record, creating it under the inventory's.

        Idempotent: the lookup is on ``res_model``/``res_id``, never on the
        name, so renaming the record does not orphan its documents.
        """
        self.ensure_one()
        directory = self.env["dms.directory"].sudo().search([
            ("res_model", "=", record._name),
            ("res_id", "=", record.id),
            ("parent_id", "=", self._dms_ensure_directory().id),
        ], limit=1)
        if directory:
            return directory
        return self.env["dms.directory"].sudo().create({
            "name": record.display_name or "%s,%s" % (record._name, record.id),
            "parent_id": self._dms_ensure_directory().id,
            "storage_id": self._dms_ensure_directory().storage_id.id,
            "is_root_directory": False,
            "res_model": record._name,
            "res_id": record.id,
        })

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------
    def _get_retention_documents(self):
        """Return the documents filed against this inventory.

        The inventory owns the retention decision — ``dry_run``,
        ``restrict_objects()``, the recycle model. This only answers which
        documents belong to it, so the run can report them instead of acting
        on data records while silently ignoring the files that describe them.
        Read-only: it neither restricts nor deletes.
        """
        self.ensure_one()
        directory = self.dms_directory_id
        if not directory:
            return self.env["dms.file"]
        return self.env["dms.file"].search(
            [("directory_id", "child_of", directory.ids)]
        )

    def _get_held_objects(self):
        """The inventory's objects under legal hold.

        ``gdpr_inventory`` filters held objects out of the restriction set, so
        the documents of a held record are not restricted either — but they
        must still be reported as held rather than silently dropped.

        The hold is owned by ``gdpr-legal-hold`` in ``odoo-gdpr``; this only
        reads it, and returns nothing when that change is not installed.
        """
        self.ensure_one()
        if "legal_hold" not in self.env["gdpr.object"]._fields:
            return self.env["gdpr.object"]
        return super()._get_held_objects()

    def _get_retention_documents_held(self):
        """The filed documents whose record is under legal hold.

        The hold lives on ``gdpr.object`` (owned by ``gdpr-legal-hold`` in
        ``odoo-gdpr``), never on ``dms.file``: a hold is a preservation duty on
        the data, not a property of one copy of it. The bridge therefore reads
        the hold; it never adds or releases one.
        """
        self.ensure_one()
        # A document filed against the inventory itself describes the
        # processing, not one data subject, so a hold on any of its records
        # preserves it. A document filed against one record is held only when
        # that record is — otherwise one dispute would hide the rest of the
        # batch from the report.
        held_refs = {
            (gdpr_object.object_model, gdpr_object.object_res_id)
            for gdpr_object in self._get_all_held_objects()
        }
        if not held_refs:
            return self.env["dms.file"]
        return self._get_retention_documents().filtered(
            lambda file_: file_.res_model == self._name
            or (file_.res_model, file_.res_id) in held_refs
        )

    def _get_all_held_objects(self):
        """The inventory's objects under hold, ignoring the restriction domain.

        ``_get_held_objects()`` narrows by ``restrict_domain`` and, for a
        consent-based processing, by withdrawn consents. A hold is not subject
        to either: it is a preservation duty that outranks the selection the
        officer happened to configure. Asking whether *any* object of this
        processing is held therefore must not go through that domain.
        """
        self.ensure_one()
        if "legal_hold" not in self.env["gdpr.object"]._fields:
            return self.env["gdpr.object"]
        return self.env["gdpr.object"].search([
            ("gdpr_id", "=", self.id),
            ("legal_hold", "=", True),
        ])

    def restrict_objects(self):
        """Run the inventory's restriction, reporting the documents it carries.

        The inventory decides what to restrict; this adds the document half to
        the same summary, so one call answers both "which records" and "which
        files describe them".
        """
        self.ensure_one()
        summary = super().restrict_objects()
        # The documents belong to the inventory, not to one of its gdpr.object
        # rows: a processing agreement describes the processing, not a single
        # data subject. They follow the inventory's retention as a whole, so
        # they are reported whenever the inventory is a restriction candidate
        # at all — not filtered against the object set, which would always be
        # empty for them.
        # A document is either filed against the inventory itself (an
        # agreement, a policy — it describes the processing) or against one of
        # the records the inventory covers (a contract for one customer). The
        # first is a candidate whenever the inventory is; the second only when
        # its own record is, so a held record does not hide the rest of the
        # batch from the report.
        held_refs = {
            (gdpr_object.object_model, gdpr_object.object_res_id)
            for gdpr_object in self._get_all_held_objects()
        }
        summary["documents"] = self._get_retention_documents().filtered(
            lambda file_: (
                file_.res_model == self._name
                or (file_.res_model, file_.res_id) not in held_refs
            )
        )
        summary["documents_held"] = self._get_retention_documents_held()
        if self.dry_run:
            _logger.info(
                "restrict_objects: dry run for inventory %s, %s documents would "
                "be restricted, %s are under legal hold",
                self.name,
                len(summary["documents"]),
                len(summary["documents_held"]),
            )
        return summary
