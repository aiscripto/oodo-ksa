{
    "name": "SA Branch Inventory, Sales & VAT Reports",
    "version": "18.0.2.0.0",
    "category": "Reporting",
    "summary": "Date-range Stock Balance & Movement, Receipts, Transfers, Branch Sales & VAT, and Accounting VAT Analysis (Payable vs Receivable)",
    "depends": ["sa_department_access", "stock_account", "sale_stock", "account", "report_xlsx"],
    "data": [
        "security/ir.model.access.csv",
        "wizard/branch_report_wizard_views.xml",
        "wizard/vat_analysis_wizard_views.xml",
        "report/branch_report_templates.xml",
        "report/vat_analysis_templates.xml",
        "views/branch_report_menus.xml",
    ],
    "installable": True,
    "license": "LGPL-3",
}
