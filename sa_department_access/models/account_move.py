from datetime import timedelta

from odoo import _, api, fields, models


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

    def copy_data(self, default=None):
        default = dict(default or {})
        vals_list = super().copy_data(default)
        is_reversal = bool(default.get("reversed_entry_id"))
        if not is_reversal:
            for move, vals in zip(self, vals_list):
                if move.move_type in ("out_invoice", "out_refund", "in_invoice", "in_refund"):
                    today = fields.Date.context_today(move)
                    if not default.get("invoice_date"):
                        vals["invoice_date"] = today
                    if not default.get("date"):
                        lock_date = move.company_id._get_user_fiscal_lock_date(move.journal_id)
                        vals["date"] = max(today, lock_date + timedelta(days=1))
        return vals_list

    def action_copy_invoice(self):
        """Duplicate selected invoice(s)/bill(s) into new draft document(s) and open them."""
        invoices = self.filtered(lambda m: m.move_type in ("out_invoice", "out_refund", "in_invoice", "in_refund"))
        if not invoices:
            invoices = self
        copied = self.browse()
        for move in invoices:
            copied |= move.copy()

        move_type = copied[:1].move_type
        action_xmlid = {
            "in_invoice": "account.action_move_in_invoice_type",
            "in_refund": "account.action_move_in_refund_type",
            "out_refund": "account.action_move_out_refund_type",
        }.get(move_type, "account.action_move_out_invoice_type")
        action = self.env["ir.actions.actions"]._for_xml_id(action_xmlid)
        action["display_name"] = _("Copied Documents")
        if len(copied) == 1:
            form_view = [(self.env.ref("account.view_move_form").id, "form")]
            if "views" in action:
                action["views"] = form_view + [(s, v) for s, v in action["views"] if v != "form"]
            else:
                action["views"] = form_view
            action["res_id"] = copied.id
        else:
            action["domain"] = [("id", "in", copied.ids)]
        return action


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
