from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    department_fiscal_position_id = fields.Many2one(
        "account.fiscal.position",
        string="Default Fiscal Position",
        domain="[('company_id', '=', company_id)]",
        help="Automatically applied on Sales Orders using this warehouse when no user-level Fiscal Position overrides it.",
    )
    department_analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Default Analytic Account",
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help="Fallback analytic account applied on Sales Order lines using this warehouse.",
    )
