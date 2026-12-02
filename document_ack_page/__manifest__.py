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

{
    'name': 'Document: Acknowledgement of Pages',
    'version': '18.0.1.4.0',
    'summary': 'A wiki page can be acknowledged, with the same coverage '
               'question as a law.',
    'category': 'Productivity/Documents',
    'description': '''
Document Acknowledgement of Pages
=================================

    Makes `document.page` an acknowledgement source. A policy, a routine or a
    work instruction living in the wiki can then be sent out for reading, and
    the same two numbers a law shows become available: how many should have
    read it, and how many have read the version in force.

    WHY A SEPARATE MODULE: document_ack depends on hr alone and knows nothing
    about the wiki; document_page knows nothing about acknowledgements. Binding
    them here keeps both installable without the other, and keeps the bridge as
    thin as a bridge should be — fields, two computes and two actions.

    WHY THE VERSION IS THE HISTORY: a page's content is versioned by
    document.page.history. Using that as the marker means an edited routine
    goes stale on its own, exactly as an amended law does. Nobody has to
    remember to re-issue it.

    ⚠ A PAGE WITH NO HISTORY CANNOT BE ACKNOWLEDGED. `_ack_version_label`
    returns False when there is no history row, and document_ack refuses to
    record a reading against a document that cannot say which version was read.
    That is deliberate: the first save creates history, so the page is
    acknowledgeable from its first edit onwards.

    Deliberately NOT included: sending on save, a cron that re-issues stale
    pages, or an approval step. An acknowledgement records that a person read
    something; approval is base_tier_validation's job.
    ''',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-document/document_ack_page',
    'license': 'AGPL-3',
    'depends': [
        'document_ack',
        'document_page',
    ],
    'data': [
        'views/document_page_views.xml',
    ],
    'application': False,
    'installable': True,
    'auto_install': False,
}
