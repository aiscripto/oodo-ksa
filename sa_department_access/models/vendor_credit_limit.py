from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResPartner(models.Model):
    _inherit = "res.partner"

    use_vendor_credit_limit = fields.Boolean(
        string="Vendor Credit Limit",
        company_dependent=True,
        help="Enable checking and blocking purchases/bills that exceed our Payable Limit with this vendor.",
    )
    vendor_credit_policy = fields.Selection(
        [
            ("block", "Strictly Block Over Limit"),
            ("warn", "Warn Only"),
        ],
        string="When Limit Exceeded",
        default="block",
        required=True,
        company_dependent=True,
    )
    vendor_unbilled_po_amount = fields.Monetary(
        string="Unbilled Confirmed POs",
        compute="_compute_vendor_credit_metrics",
        currency_field="currency_id",
        groups="purchase.group_purchase_user,account.group_account_invoice,account.group_account_readonly",
    )
    vendor_credit_used = fields.Monetary(
        string="Vendor Credit Used",
        compute="_compute_vendor_credit_metrics",
        currency_field="currency_id",
        groups="purchase.group_purchase_user,account.group_account_invoice,account.group_account_readonly",
    )
    vendor_credit_remaining = fields.Monetary(
        string="Remaining Vendor Credit",
        compute="_compute_vendor_credit_metrics",
        currency_field="currency_id",
        groups="purchase.group_purchase_user,account.group_account_invoice,account.group_account_readonly",
    )

    def _get_unbilled_po_exposure(self, company, exclude_po_id=False, exclude_bill=False):
        """Return tax-included unbilled amount of confirmed POs in company currency."""
        self.ensure_one()
        comm = self.commercial_partner_id
        domain = [
            ("company_id", "=", company.id),
            ("state", "in", ("purchase", "done")),
            ("order_id.partner_id.commercial_partner_id", "=", comm.id),
            ("display_type", "=", False),
            ("product_qty", ">", 0.0),
        ]
        if exclude_po_id:
            domain.append(("order_id", "!=", exclude_po_id))

        po_lines = self.env["purchase.order.line"].sudo().search(domain)

        # Subtract PO quantities already represented on a draft vendor bill being validated
        # so converting an already-approved PO into a Vendor Bill never double-counts exposure.
        bill_qty_by_po_line = {}
        if exclude_bill:
            for b_line in exclude_bill.invoice_line_ids:
                if b_line.purchase_line_id:
                    pid = b_line.purchase_line_id.id
                    qty_in_po_uom = b_line.product_uom_id._compute_quantity(
                        b_line.quantity, b_line.purchase_line_id.product_uom
                    ) if b_line.product_uom_id and b_line.purchase_line_id.product_uom else b_line.quantity
                    bill_qty_by_po_line[pid] = bill_qty_by_po_line.get(pid, 0.0) + qty_in_po_uom

        total = 0.0
        comp_curr = company.currency_id
        for line in po_lines:
            already_billed = line.qty_invoiced + bill_qty_by_po_line.get(line.id, 0.0)
            unbilled_qty = max(0.0, line.product_qty - already_billed)
            if unbilled_qty <= 0.0:
                continue
            ratio = unbilled_qty / line.product_qty
            amt = line.price_total * ratio
            if line.currency_id and line.currency_id != comp_curr:
                dt = (line.order_id.date_order.date() if line.order_id.date_order else fields.Date.context_today(self))
                amt = line.currency_id._convert(amt, comp_curr, company, dt)
            total += amt
        return comp_curr.round(total)

    @api.depends_context("company")
    def _compute_vendor_credit_metrics(self):
        company = self.env.company
        for partner in self:
            comm = partner.commercial_partner_id.sudo().with_company(company)
            payable = max(0.0, comm.debit or 0.0)
            unbilled = comm._get_unbilled_po_exposure(company)
            used = company.currency_id.round(payable + unbilled)
            partner.vendor_unbilled_po_amount = unbilled
            partner.vendor_credit_used = used
            partner.vendor_credit_remaining = (
                company.currency_id.round((comm.debit_limit or 0.0) - used)
                if comm.use_vendor_credit_limit and comm.debit_limit > 0.0
                else 0.0
            )

    def _evaluate_vendor_credit_limit(
        self, company, additional_amount=0.0, exclude_po_id=False, exclude_bill=False
    ):
        """Evaluate projected vendor payable + unbilled POs against partner debit_limit."""
        self.ensure_one()
        company = company or self.env.company
        comm = self.commercial_partner_id.sudo().with_company(company)
        if not comm.use_vendor_credit_limit or (comm.debit_limit or 0.0) <= 0.0:
            return {"exceeded": False, "policy": comm.vendor_credit_policy or "block"}

        payable = max(0.0, comm.debit or 0.0)
        unbilled = comm._get_unbilled_po_exposure(
            company, exclude_po_id=exclude_po_id, exclude_bill=exclude_bill
        )
        current_used = company.currency_id.round(payable + unbilled)
        projected = company.currency_id.round(current_used + additional_amount)
        limit = comm.debit_limit
        exceeded = projected > limit + (company.currency_id.rounding / 2.0)
        return {
            "exceeded": exceeded,
            "policy": comm.vendor_credit_policy or "block",
            "partner_name": comm.display_name,
            "currency": company.currency_id.name,
            "limit": limit,
            "payable": payable,
            "unbilled_po": unbilled,
            "current_used": current_used,
            "additional": additional_amount,
            "projected": projected,
            "excess": company.currency_id.round(projected - limit),
        }


def _format_vendor_limit_message(res):
    return _(
        "Vendor Credit Limit exceeded for %(vendor)s!\n"
        "• Credit Limit: %(limit).2f %(curr)s\n"
        "• Current Unpaid Payable: %(payable).2f %(curr)s\n"
        "• Other Unbilled Confirmed POs: %(unbilled).2f %(curr)s\n"
        "• This Document: %(add).2f %(curr)s\n"
        "• Projected Exposure: %(proj).2f %(curr)s (Over limit by %(excess).2f %(curr)s)",
        vendor=res["partner_name"],
        limit=res["limit"],
        payable=res["payable"],
        unbilled=res["unbilled_po"],
        add=res["additional"],
        proj=res["projected"],
        excess=res["excess"],
        curr=res["currency"],
    )


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    show_vendor_credit_warning = fields.Boolean(compute="_compute_vendor_credit_warning")
    vendor_credit_warning = fields.Text(compute="_compute_vendor_credit_warning")

    def _get_vendor_credit_evaluation(self):
        self.ensure_one()
        if not self.partner_id or self.state in ("purchase", "done", "cancel"):
            return {"exceeded": False, "policy": "block"}
        comp = self.company_id or self.env.company
        amt = self.amount_total
        if self.currency_id and self.currency_id != comp.currency_id:
            dt = self.date_order.date() if self.date_order else fields.Date.context_today(self)
            amt = self.currency_id._convert(amt, comp.currency_id, comp, dt)
        excl_id = self.id if isinstance(self.id, int) else False
        return self.partner_id._evaluate_vendor_credit_limit(
            comp, additional_amount=amt, exclude_po_id=excl_id
        )

    @api.depends("partner_id", "amount_total", "currency_id", "company_id", "state")
    def _compute_vendor_credit_warning(self):
        for order in self:
            res = order._get_vendor_credit_evaluation()
            order.show_vendor_credit_warning = bool(res.get("exceeded"))
            order.vendor_credit_warning = _format_vendor_limit_message(res) if res.get("exceeded") else False

    def button_confirm(self):
        for order in self:
            res = order._get_vendor_credit_evaluation()
            if res.get("exceeded") and res.get("policy") == "block":
                raise ValidationError(_format_vendor_limit_message(res))
        return super().button_confirm()


class AccountMove(models.Model):
    _inherit = "account.move"

    show_vendor_credit_warning = fields.Boolean(compute="_compute_vendor_credit_warning")
    vendor_credit_warning = fields.Text(compute="_compute_vendor_credit_warning")

    def _get_vendor_credit_evaluation(self):
        self.ensure_one()
        if not self.partner_id or self.move_type != "in_invoice" or self.state != "draft":
            return {"exceeded": False, "policy": "block"}
        comp = self.company_id or self.env.company
        amt = self.amount_total
        if self.currency_id and self.currency_id != comp.currency_id:
            dt = self.invoice_date or self.date or fields.Date.context_today(self)
            amt = self.currency_id._convert(amt, comp.currency_id, comp, dt)
        return self.partner_id._evaluate_vendor_credit_limit(
            comp, additional_amount=amt, exclude_bill=self
        )

    @api.depends(
        "partner_id",
        "move_type",
        "state",
        "amount_total",
        "currency_id",
        "company_id",
        "invoice_line_ids.purchase_line_id",
    )
    def _compute_vendor_credit_warning(self):
        for move in self:
            res = move._get_vendor_credit_evaluation()
            move.show_vendor_credit_warning = bool(res.get("exceeded"))
            move.vendor_credit_warning = _format_vendor_limit_message(res) if res.get("exceeded") else False

    def action_post(self):
        for move in self:
            res = move._get_vendor_credit_evaluation()
            if res.get("exceeded") and res.get("policy") == "block":
                raise ValidationError(_format_vendor_limit_message(res))
        return super().action_post()
