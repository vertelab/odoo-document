{
    "name": "DMS WebDAV",
    "summary": "Access OCA DMS documents via WebDAV",
    "version": "1.0.0",
    "category": "Document Management",
    "author": "Vertel AB",
    "website": "https://vertel.se/apps/odoo-document/dms_webdav",
    "license": "AGPL-3",
    "depends": ["dms", "web", "http_routing"],
    "data": [
        # #if VERSION >= "20.0"
        "security/ir.access.csv",
        # #else
        "security/ir.model.access.csv",
        # #endif
        # Keep the DMS upload ceiling aligned with Odoo's own
        # `web.max_file_upload_size`. Without this, a database whose Odoo
        # limit is raised to 512 MB still rejects a 200 MB WebDAV upload at
        # the DMS default of 25 MB -- a ceiling nobody set and nobody could
        # see. Restored: 5d73db9 edited only the generated manifest, so
        # fa41dea's pfiles sync dropped it.
        #
        # Deliberately outside the version branch: 18.0 and 20.0 disagree on
        # the security CSV filename, but they share this ceiling.
        "data/ir_config_parameter_data.xml",
    ],
    "installable": True,
    "application": False,
    "description": """
WebDAV endpoint for OCA Document Management System at /webdav/.
Allows external clients (Nautilus, Windows Explorer, etc.) to mount
and work with DMS directories and files via the WebDAV protocol.
    """,
}
