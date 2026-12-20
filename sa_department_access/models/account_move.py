from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        move_type = res.get("move_type") or self.env.context.get("default_move_type")
        if move_type in ("out_invoice", "out_refund"):
            if "invoice_date" in fields_list and not res.get("invoice_date"):
                res["invoice_date"] = fields.Date.context_today(self)
            user = self.env.user.sudo()
            comp_id = res.get("company_id") or self.env.company.id
            fp = user.department_fiscal_position_id
            if "fiscal_position_id" in fields_list and fp and (not fp.company_id or fp.company_id.id == comp_id):
                res["fiscal_position_id"] = fp.id
            journal = user.department_sale_journal_id
            if "journal_id" in fields_list and journal and journal.company_id.id == comp_id:
                res["journal_id"] = journal.id
        return res

    @api.depends("partner_id", "partner_shipping_id", "company_id", "invoice_user_id")
    def _compute_fiscal_position_id(self):
        super()._compute_fiscal_position_id()
        for move in self:
            if move.is_sale_document():
                salesperson = (move.invoice_user_id or self.env.user).sudo()
                fp = salesperson.department_fiscal_position_id
                if fp and (not fp.company_id or fp.company_id == move.company_id):
                    move.fiscal_position_id = fp


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            if (
                not line.analytic_distribution
                and line.display_type == "product"
                and line.move_id.is_sale_document(include_receipts=True)
            ):
                salesperson = line.move_id.invoice_user_id or self.env.user
                dist = salesperson._get_department_analytic_distribution(line.company_id)
                if dist:
                    line.analytic_distribution = dist
