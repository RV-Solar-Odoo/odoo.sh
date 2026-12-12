{
    "name": "Documents Customizations",
    "version": "19.0.1.1.0",
    "category": "Productivity/Documents",
    "summary": "Opens the staff SOPs from Sales, Inventory, Barcode, CRM, Purchase, Helpdesk, and Accounting",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": ["documents", "sale", "stock_barcode"],
    "application": False,
    "data": [
        "data/sop_documents.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "int_documents_customizations/static/src/sop_help.scss",
            "int_documents_customizations/static/src/sop_help.xml",
            "int_documents_customizations/static/src/sop_help.js",
        ],
    },
}
