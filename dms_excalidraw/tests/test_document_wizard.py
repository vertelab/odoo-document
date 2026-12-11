# -*- coding: utf-8 -*-
"""Tests for the shared "New document" wizard (`dms.document.wizard`).

WHY THIS FILE EXISTS
====================
The wizard declared a field whose comodel (`euro_office.odoo.templates`)
belongs to a module this one does not depend on. Odoo logged

    Field dms.document.wizard.office_template_id with unknown comodel_name
    'euro_office.odoo.templates'

and swapped the comodel for its `_unknown` stub. The field then returned an
`_unknown` recordset, and `Many2one.convert_to_read` raised

    AttributeError: '_unknown' object has no attribute 'id'

on EVERY read of the form — so the dialog could not be opened at all, for
whiteboards and office documents too. The web client reads the whole form on
each onchange, which is why a field for an uninstalled feature took the whole
feature down.

The regression test is `test_no_field_points_at_a_missing_comodel`: it walks
every relational field on the wizard and asserts that none of them landed on
`_unknown`. That is the exact failure, stated as a contract, and it stays
valid when a future module adds a field of its own.
"""

from odoo.tests import tagged

from odoo.addons.base.tests.common import BaseCommon


@tagged("post_install", "-at_install")
class TestDocumentWizard(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wizard_model = cls.env["dms.document.wizard"]
        cls.creator_model = cls.env["dms.document.creator"]

    # ------------------------------------------------------------------
    # The regression: no field may point at a model that is not installed
    # ------------------------------------------------------------------
    def test_no_field_points_at_a_missing_comodel(self):
        """No relational field on the wizard resolves to `_unknown`.

        `_unknown` is Odoo's stub for a comodel that does not exist in the
        registry. A field that resolves to it is not merely useless: reading
        it raises, and the form cannot be rendered.
        """
        broken = [
            name
            for name, field in self.wizard_model._fields.items()
            if getattr(field, "relational", False)
            and field.comodel_name == "_unknown"
        ]
        self.assertEqual(
            broken,
            [],
            "these wizard fields name a model that is not installed, which "
            "makes the form unreadable: %s" % ", ".join(broken),
        )

    def test_the_form_can_be_read(self):
        """Reading every stored field of a wizard does not raise.

        This is the call the web client makes on each onchange; it is the one
        that raised `'_unknown' object has no attribute 'id'`.
        """
        wizard = self.wizard_model.create(
            {
                "directory_id": self._make_directory().id,
                "name": "Protokoll",
            }
        )
        values = wizard.read(list(self.wizard_model._fields))
        self.assertEqual(values[0]["id"], wizard.id)

    # ------------------------------------------------------------------
    # The registry the wizard builds its type list from
    # ------------------------------------------------------------------
    def test_type_list_comes_from_the_registry(self):
        """The selection matches what the creators registered."""
        creators = self.creator_model.get_creators()
        self.assertTrue(creators, "at least one creator must be registered")
        self.assertEqual(
            self.wizard_model._selection_document_type(),
            [(creator["key"], creator["label"]) for creator in creators],
        )

    def test_default_type_is_the_first_creator(self):
        """The default type is a key that exists in the selection."""
        keys = [key for key, _label in self.wizard_model._selection_document_type()]
        self.assertIn(self.wizard_model._default_document_type(), keys)

    def test_blank_document_is_a_valid_source(self):
        """`blank` and `dms` are offered; nothing else is assumed."""
        sources = [
            key for key, _label in self.wizard_model._selection_template_source()
        ]
        self.assertEqual(sources, ["blank", "dms"])

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _make_directory(self):
        storage = self.env["dms.storage"].create(
            {"name": "Wizard Storage", "save_type": "file"}
        )
        return self.env["dms.directory"].create(
            {
                "name": "Protokoll",
                "is_root_directory": True,
                "storage_id": storage.id,
            }
        )
