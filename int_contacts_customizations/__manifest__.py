{
    "name": "Contacts Customizations",
    "version": "19.0.1.8.0",
    "category": "Sales/CRM",
    "summary": "Dealer account email, portal role, and the sales rep card on My Portal",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": ["contacts", "portal", "auth_signup", "sales_team", "account"],
    "application": False,
    "data": [
        "data/mail_template.xml",
        "data/partner_categories.xml",
        "views/res_partner_views.xml",
        "views/contact_menus.xml",
        "views/contact_apps.xml",
        "views/portal_templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "int_contacts_customizations/static/src/scss/portal_sales_rep.scss",
            "int_contacts_customizations/static/src/scss/portal_addresses.scss",
            "int_contacts_customizations/static/src/js/address_tabs.js",
            "int_contacts_customizations/static/src/scss/portal_users.scss",
            "int_contacts_customizations/static/src/js/portal_users.js",
        ],
    },
}
