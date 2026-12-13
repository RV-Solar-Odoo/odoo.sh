{
    "name": "Hide Odoo Branding",
    "version": "19.0.1.3.0",
    "category": "Website/Website",
    "summary": "Remove Powered by Odoo from pages and emails, and add the company signature to wrapped emails",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": ["web", "portal", "mail", "auth_signup"],
    "application": False,
    "data": [
        "views/templates.xml",
        "views/email_signature.xml",
        "views/mail_template_views.xml",
    ],
    # Save and Discard on every backend form: written-out buttons next to their icons,
    # same place and hotkeys. Here because this module is installed everywhere; the
    # back-office theme (int_web_customizations) is not in use.
    "assets": {
        "web.assets_backend": [
            "int_hide_odoo_branding/static/src/xml/form_status_indicator.xml",
        ],
    },
    "post_init_hook": "post_init_hook",
}
