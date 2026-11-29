# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo SA, Open Source Management Solution, third party addon
#    Copyright (C) 2022- Vertel Sverige AB (<https://vertel.se>).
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
#    along with this program. If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

{
    'name': 'Document: DMS GDPR',
    'version': '18.0.1.0.0',
    'summary': 'A document directory for every GDPR inventory.',
    'description': '''
Document: DMS GDPR
==================

Gives every ``gdpr.inventory`` a document directory of its own, so the data
processing agreement (Art. 28), the DPIA, the policies and the generated
Article 30 register live with the processing activity they belong to.

Access mode is ``inherit``, and here that is a legal requirement rather than a
convenience: a processing agreement may only be read by someone who may read
the inventory it belongs to. ``inherit`` makes the directory inherit the
inventory's own ``ir.rule`` instead of introducing a second access group that
would have to be kept in sync with it. That requires the storage to be
``save_type='attachment'`` with ``inherit_access_from_parent_record`` set,
because ``dms.security.mixin`` hardcodes both when it resolves inherited
access.

Filed documents are tagged with their GDPR document type (processing
agreement, DPIA, policy, Article 30 register), so they can be found by purpose
and type and not only by file name.

This module does not auto-install: filing compliance documents is a deliberate
choice, not a side effect of having the inventory installed.
    ''',
    'category': 'Document Management',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-document/dms_gdpr',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-document',
    'depends': ['dms', 'dms_record', 'gdpr_inventory'],
    'auto_install': False,
    'data': [
        'data/gdpr_inventory_data.xml',
        'views/gdpr_inventory_views.xml',
        'views/gdpr_ropa_generation_views.xml',
    ],
}
