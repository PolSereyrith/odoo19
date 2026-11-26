{
    "name": "Business Overview Dashboard (Native Odoo)",
    "version": "19.0.1.5.3",
    "category": "Productivity/Dashboard",
    "summary": "Publishes the product business overview as a native Odoo Spreadsheet Dashboard",
    "description": """
Native Odoo Spreadsheet Dashboard for the linked product catalogue.

It reads the existing linked product catalogue and standard Invoicing, Purchase,
and Inventory records. It keeps the standard Dashboard application navigation intact
and does not modify the separate School System dashboard.
    """,
    "author": "Custom Add-ons",
    "license": "LGPL-3",
    "depends": [
        "spreadsheet_dashboard",
        "web",
        "account",
        "purchase_stock",
        "enroll_system",
    ],
    "data": [
        "data/dashboard.xml",
        "data/ir_cron.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
    "post_init_hook": "post_init_hook",
}
