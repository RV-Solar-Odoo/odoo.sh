{
    'name': "RV Solar Kit Builder Teaser",
    'version': "19.0.1.0.0",
    'category': "Website",
    'summary': "Homepage snippet that shows, step by step, how the Kit Builder puts a power system together",
    'author': "Internal",
    'license': "LGPL-3",
    # rvs_website loads the Archivo headline font on every page.
    'depends': ['website', 'rvs_website'],
    'data': [
        'views/snippets/s_kit_builder_teaser.xml',
        'views/snippets/snippets.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'rvs_website_kit_teaser/static/src/snippets/s_kit_builder_teaser/kit_teaser.scss',
            'rvs_website_kit_teaser/static/src/snippets/s_kit_builder_teaser/kit_teaser.js',
        ],
        'website.website_builder_assets': [
            'rvs_website_kit_teaser/static/src/builder/kit_teaser_option.js',
            'rvs_website_kit_teaser/static/src/builder/kit_teaser_option.xml',
        ],
        'html_builder.iframe_add_dialog': [
            'rvs_website_kit_teaser/static/src/snippets/s_kit_builder_teaser/kit_teaser.preview.scss',
        ],
    },
    'installable': True,
    'application': False,
}
