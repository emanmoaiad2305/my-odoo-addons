# -*- coding: utf-8 -*-
{
    "name": "Unitized Products: Serial + IMEI as Product Identity",
    "version": "19.0.1.1.9",
    "category": "Inventory",
    "summary": "Create separate products with same name but different Serial/IMEI1/IMEI2.",
    "depends": ["stock", "product", "contacts", "web"],
    "data": [
        "security/ir.model.access.csv",
        "data/merchant_location.xml",

        # UI-only: force products open in List and show required columns
        "views/product_views.xml",
        "views/product_action_override.xml",
        "views/merchant_views.xml",
        "views/stock_location_views.xml",
        "views/stock_picking_views.xml",
        "views/stock_move_line_views.xml",
        "views/transfer_to_merchant_wizard.xml",
        "views/import_units_wizard_views.xml",
        "views/stock_picking_list_views.xml",
        "views/stock_movement_report_views.xml",
        "views/salesperson_holding_report_views.xml",
        "views/wh_stock_summary_report_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "unitized_product_ids/static/src/js/no_grouping_integer_field.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "LGPL-3",
    'post_init_hook': 'post_init_hook',
}
