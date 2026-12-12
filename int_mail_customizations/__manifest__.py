{
    "name": "Mail Customizations",
    "version": "19.0.1.0.0",
    "category": "Productivity/Discuss",
    "summary": "A to-do when an email server loses its connection",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": ["mail"],
    "application": False,
    "auto_install": True,
    "post_init_hook": "post_init_hook",
    "data": [
        "views/res_config_settings_views.xml",
    ],
}
