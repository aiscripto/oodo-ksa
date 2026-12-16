{
    "name": "SA Department Access & Defaults",
    "version": "18.0.1.5.0",
    "category": "Sales/Accounting",
    "summary": "3-tier Super-Admin / Company Admin / Department User governance, roles, warehouse isolation, last purchase rate, and auto defaults",
    "depends": ["sale_stock", "account", "analytic", "purchase"],
    "data": [
        "security/ir_rule.xml",
        "security/ir.model.access.csv",
        "views/department_role_views.xml",
        "views/res_users_views.xml",
        "views/stock_warehouse_views.xml",
        "views/last_purchase_rate_views.xml",
        "views/stock_in_hand_views.xml",
    ],
    "installable": True,
    "license": "LGPL-3",
}
