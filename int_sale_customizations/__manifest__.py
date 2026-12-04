{
    "name": "Sales Customizations",
<<<<<<< HEAD
    "version": "19.0.1.14.10",
=======
    "version": "19.0.1.19.0",
>>>>>>> c34289b (Dealer checkout: delivery addresses in My Business Locations and Customer Addresses tabs, as on My Portal, each with a search box and its own Add Address (Customer presets a drop-ship address). The tab with the current delivery address opens first; billing and retail checkout are unchanged.)
    "category": "Sales/Sales",
    "summary": "Dealer orders, checkout, and customer quotes priced at MAP or MSRP",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": [
        "sale_stock",
        "stock_delivery",
        "website_sale",
        "account",
        "payment",
        "loyalty",
        "sale_loyalty",
        "int_contacts_customizations",
        "int_inventory_customizations",
        "int_account_customizations",
        "int_victron_stock",
        "int_shippo_customizations",
        "int_crm_customizations",
    ],
    "application": False,
    "data": [
        "security/ir.model.access.csv",
        "security/dealer_quote_rules.xml",
        "views/portal_templates.xml",
        "views/quote_templates.xml",
        "views/res_partner_views.xml",
        "views/favorite_templates.xml",
        "views/checkout_templates.xml",
        "views/sale_order_views.xml",
        "views/res_config_settings_views.xml",
        "views/product_dealer_price_views.xml",
        "report/dealer_quote_report.xml",
        "report/sale_order_report.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "int_sale_customizations/static/src/scss/portal_tracking.scss",
            "int_sale_customizations/static/src/scss/favorites.scss",
            "int_sale_customizations/static/src/scss/quotes.scss",
            "int_sale_customizations/static/src/js/favorites.js",
            "int_sale_customizations/static/src/js/quotes.js",
<<<<<<< HEAD
=======
            "int_sale_customizations/static/src/js/po_upload.js",
            "int_sale_customizations/static/src/js/checkout_addresses.js",
>>>>>>> c34289b (Dealer checkout: delivery addresses in My Business Locations and Customer Addresses tabs, as on My Portal, each with a search box and its own Add Address (Customer presets a drop-ship address). The tab with the current delivery address opens first; billing and retail checkout are unchanged.)
        ],
    },
}
