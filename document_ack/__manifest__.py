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
    'name': 'Document: Acknowledgement',
    'version': '1.2',
    # Version ledger: 18.0 = Odoo version. 1 = Major. Non regressionable code.
    # 0 = Minor. 1 = Bug fixes
    'summary': 'Who read which version of which document, and when.',
    'category': 'Productivity/Documents',
    'description': '''
Document Acknowledgement
========================

    A record that a person has been informed of a specific version of a
    document. Not that they agreed to it — that they read it.

    WHY a version and not a tick: a tick in a spreadsheet says "Anna has read
    the alcohol act". It cannot answer the question an inspector actually asks,
    which is "has Anna read the version that applies now". So an
    acknowledgement carries three things a tick cannot:

        the document    which one
        the version     the marker the document reported at the time
        the date        when

    Because the version is COPIED at the moment of reading, and the document
    keeps moving, staleness falls out of comparing the two. Nobody has to
    remember to check.

    WHY res_model/res_id rather than a foreign key per document type: the
    number of document types grows. A law, a processing activity, a contract
    and a policy all need the same record, and a column per type would need a
    new nullable field and a new CHECK constraint every time one is added.
    This is the pattern ir.attachment and mail.message already use.

    WHY the party is an hr.employee and not a res.users: an account outlives
    the employment it belongs to. A consultant who left still has a login. An
    acknowledgement should follow the employment, not the account.

    A document becomes a source by implementing document.acknowledgement.source
    and answering one question: what is your version marker right now.

    Features:

        - One acknowledgement model for any document type
        - Version copied at reading time, staleness computed by comparison
        - Coverage per document: who is missing, who is stale, who is current
        - Coverage per person: which documents addressed to their roles are out
        - Role grouping so coverage can be asked per staff group
        - Optional mirroring to the employee CV line

    Deliberately NOT included: any approval workflow. An acknowledgement
    records that a person has read something, never that the organisation has
    accepted it. Approval of an agreement belongs to base_tier_validation.
    Mixing the two produces half a workflow engine inside a ledger.
    ''',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-document/document_ack',
    'license': 'AGPL-3',
    'depends': [
        'hr',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/security.xml',
        'data/ack_role_data.xml',
        'views/document_acknowledgement_views.xml',
        'views/hr_employee_views.xml',
        'views/res_users_views.xml',
        'views/menu.xml',
    ],
    'application': False,
    'installable': True,
    'auto_install': False,
}
