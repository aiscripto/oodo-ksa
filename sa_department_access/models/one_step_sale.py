from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = "sale.order"

    is_direct_sale = fields.Boolean(
        string="Direct Sale",
        default=False,
        copy=False,
        help="Opened directly from Sales without Quotation stages.",
    )
    direct_sale_stage = fields.Selection(
        [("draft", "Draft"), ("sale", "Completed"), ("cancel", "Cancelled")],
        string="Sale Stage",
        compute="_compute_direct_sale_stage",
    )
    posted_invoice_id = fields.Many2one(
        "account.move",
        string="Tax Invoice",
        compute="_compute_posted_invoice_id",
    )

    @api.depends("state")
    def _compute_direct_sale_stage(self):
        for order in self:
            if order.state == "sale":
                order.direct_sale_stage = "sale"
            elif order.state == "cancel":
                order.direct_sale_stage = "cancel"
            else:
                order.direct_sale_stage = "draft"

    @api.depends("invoice_ids", "invoice_ids.state", "invoice_ids.move_type")
    def _compute_posted_invoice_id(self):
        for order in self:
            invs = order.invoice_ids.filtered(
                lambda m: m.move_type == "out_invoice" and m.state != "cancel"
            ).sorted("id", reverse=True)
            order.posted_invoice_id = (invs.filtered(lambda m: m.state == "posted") or invs)[:1]

    def action_validate_sale(self):
        """One-step sale: confirm SO, auto-deliver stock, create & post Customer Invoice."""
        self.check_access("write")
        to_confirm = self.filtered(lambda o: o.state in ("draft", "sent"))
        selected_dates = {o.id: o.date_order for o in to_confirm if o.date_order}
        if to_confirm:
            to_confirm.with_context(validate_analytic=True).action_confirm()
            for order in to_confirm:
                chosen_dt = selected_dates.get(order.id)
                if chosen_dt and order.date_order != chosen_dt:
                    order.sudo().write({"date_order": chosen_dt})

        for order in self.filtered(lambda o: o.state == "sale"):
            inv_order = order.with_company(order.company_id).sudo()
            invoiceable = inv_order.order_line.filtered(
                lambda l: not l.display_type
                and float_compare(l.qty_to_invoice, 0.0, precision_rounding=l.product_uom.rounding) > 0
            )
            created_invs = self.env["account.move"]
            if invoiceable:
                created_invs = inv_order._create_invoices(final=True)

            target_invs = created_invs | inv_order.invoice_ids.filtered(
                lambda m: m.move_type == "out_invoice" and m.state == "draft"
            )
            inv_date = (
                fields.Date.context_today(order, timestamp=order.date_order)
                if order.date_order
                else fields.Date.context_today(order)
            )
            for inv in target_invs:
                upd = {}
                if inv.state == "draft" and inv.invoice_date != inv_date:
                    upd["invoice_date"] = inv_date
                if inv.state == "draft" and order.payment_term_id and inv.invoice_payment_term_id != order.payment_term_id:
                    upd["invoice_payment_term_id"] = order.payment_term_id.id
                if upd:
                    inv.write(upd)

            draft_invs = target_invs.filtered(lambda m: m.state == "draft")
            if draft_invs:
                draft_invs.action_post()
        return True

    def action_print_sale_invoice(self):
        """Print the posted Tax Invoice PDF directly from the Sales Order."""
        self.ensure_one()
        invs = (
            self.invoice_ids.filtered(lambda m: m.move_type == "out_invoice" and m.state == "posted")
            or self.invoice_ids.filtered(lambda m: m.move_type == "out_invoice" and m.state != "cancel")
        )
        if not invs:
            raise UserError(_("No invoice found for this sales order."))
        return self.env.ref("account.account_invoices").report_action(invs)
