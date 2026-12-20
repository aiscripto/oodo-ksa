{
    "name": "SA Department Access & Defaults",
    "version": "18.0.1.12.0",
    "category": "Sales/Accounting",
    "summary": "3-tier Super-Admin / Company Admin / Department User governance, roles, warehouse isolation, last purchase/sale rate, stock in hand, sale location on delivery, vendor/customer credit limits, and Prepared By printouts",
    "depends": ["sale_stock", "sale_management", "account", "analytic", "purchase", "l10n_gcc_invoice"],
    "data": [
        "security/ir_rule.xml",
        "security/ir.model.access.csv",
        "data/product_sequence.xml",
        "views/department_role_views.xml",
        "views/res_users_views.xml",
        "views/stock_warehouse_views.xml",
        "views/last_purchase_rate_views.xml",
        "views/stock_in_hand_views.xml",
        "views/vendor_credit_limit_views.xml",
        "views/report_prepared_by_views.xml",
        "views/report_tax_invoice_views.xml",
        "views/store_location_note_views.xml",
        "views/product_code_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "sa_department_access/static/src/scss/form_layout.scss",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
}
