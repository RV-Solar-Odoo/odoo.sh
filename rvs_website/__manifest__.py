{
    'name': "RV Solar Website",
    'version': "19.0.1.20.0",
    'category': "Website",
    'summary': "RV Solar website styling and frontend customizations",
    'author': "Internal",
    'license': "LGPL-3",
    'depends': ['website', 'account'],
    'data': [
        'views/templates.xml',
        'views/about_us.xml',
        'views/legal.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'rvs_website/static/src/scss/website.scss',
            'rvs_website/static/src/scss/legal.scss',
        ],
    },
    'installable': True,
    'application': False,
}
