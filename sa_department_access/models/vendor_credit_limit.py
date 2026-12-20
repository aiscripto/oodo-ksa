from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def _format_limit_message(kind, res):
    return _(
        "%(kind)s Credit Limit exceeded for %(partner)s!\n"
        "• Credit Limit: %(limit).2f %(curr)s\n"
        "• Current Unpaid Balance: %(balance).2f %(curr)s\n"
        "• Open Unbilled/Uninvoiced Orders: %(open_orders).2f %(curr)s\n"
        "• This Document: %(add).2f %(curr)s\n"
        "• Projected Exposure: %(proj).2f %(curr)s (Over limit by %(excess).2f %(curr)s)",
        kind=kind,
        partner=res["partner_name"],
        limit=res["limit"],
        balance=res["balance"],
        open_orders=res["open_orders"],
        add=res["additional"],
        proj=res["projected"],
        excess=res["excess"],
        curr=res["currency"],
    )


class ResPartner(models.Model):
    _inherit = "res.partner"

    # --- Vendor Credit Limit ---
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
        string="When Vendor Limit Exceeded",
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

    # --- Customer Credit Limit ---
    customer_credit_policy = fields.Selection(
        [
            ("block", "Strictly Block Over Limit"),
            ("warn", "Warn Only"),
        ],
        string="When Customer Limit Exceeded",
        default="block",
        required=True,
        company_dependent=True,
    )
    customer_credit_used = fields.Monetary(
        string="Customer Credit Used",
        compute="_compute_customer_credit_metrics",
        currency_field="currency_id",
        groups="sales_team.group_sale_salesman,account.group_account_invoice,account.group_account_readonly",
    )
    customer_credit_remaining = fields.Monetary(
        string="Remaining Customer Credit",
        compute="_compute_customer_credit_metrics",
        currency_field="currency_id",
        groups="sales_team.group_sale_salesman,account.group_account_invoice,account.group_account_readonly",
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
                    qty_in_po_uom = (
                        b_line.product_uom_id._compute_quantity(
                            b_line.quantity, b_line.purchase_line_id.product_uom
                        )
                        if b_line.product_uom_id and b_line.purchase_line_id.product_uom
                        else b_line.quantity
                    )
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
                dt = line.order_id.date_order.date() if line.order_id.date_order else fields.Date.context_today(self)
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

    @api.depends_context("company")
    def _compute_customer_credit_metrics(self):
        company = self.env.company
        for partner in self:
            comm = partner.commercial_partner_id.sudo().with_company(company)
            receivable = max(0.0, comm.credit or 0.0)
            to_invoice = max(0.0, comm.credit_to_invoice or 0.0)
            used = company.currency_id.round(receivable + to_invoice)
            partner.customer_credit_used = used
            partner.customer_credit_remaining = (
                company.currency_id.round((comm.credit_limit or 0.0) - used)
                if comm.use_partner_credit_limit and comm.credit_limit > 0.0
                else 0.0
            )

    def _build_limit_eval(self, company, limit, balance, open_orders, additional, policy):
        comm = self.commercial_partner_id.sudo().with_company(company)
        current_used = company.currency_id.round(balance + open_orders)
        projected = company.currency_id.round(current_used + additional)
        exceeded = projected > limit + (company.currency_id.rounding / 2.0)
        return {
            "exceeded": exceeded,
            "policy": policy or "block",
            "partner_name": comm.display_name,
            "currency": company.currency_id.name,
            "limit": limit,
            "balance": balance,
            "open_orders": open_orders,
            "current_used": current_used,
            "additional": additional,
            "projected": projected,
            "excess": company.currency_id.round(projected - limit),
        }

    def _evaluate_vendor_credit_limit(
        self, company, additional_amount=0.0, exclude_po_id=False, exclude_bill=False
    ):
        self.ensure_one()
        company = company or self.env.company
        comm = self.commercial_partner_id.sudo().with_company(company)
        if not comm.use_vendor_credit_limit or (comm.debit_limit or 0.0) <= 0.0:
            return {"exceeded": False, "policy": comm.vendor_credit_policy or "block"}
        payable = max(0.0, comm.debit or 0.0)
        unbilled = comm._get_unbilled_po_exposure(
            company, exclude_po_id=exclude_po_id, exclude_bill=exclude_bill
        )
        return comm._build_limit_eval(
            company, comm.debit_limit, payable, unbilled, additional_amount, comm.vendor_credit_policy
        )

    def _evaluate_customer_credit_limit(
        self, company, additional_amount=0.0, exclude_open_amount=0.0
    ):
        self.ensure_one()
        company = company or self.env.company
        comm = self.commercial_partner_id.sudo().with_company(company)
        if not comm.use_partner_credit_limit or (comm.credit_limit or 0.0) <= 0.0:
            return {"exceeded": False, "policy": comm.customer_credit_policy or "block"}
        receivable = max(0.0, comm.credit or 0.0)
        to_invoice = max(0.0, (comm.credit_to_invoice or 0.0) - max(0.0, exclude_open_amount or 0.0))
        return comm._build_limit_eval(
            company, comm.credit_limit, receivable, to_invoice, additional_amount, comm.customer_credit_policy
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
            order.vendor_credit_warning = _format_limit_message("Vendor", res) if res.get("exceeded") else False

    def button_confirm(self):
        for order in self:
            res = order._get_vendor_credit_evaluation()
            if res.get("exceeded") and res.get("policy") == "block":
                raise ValidationError(_format_limit_message("Vendor", res))
        return super().button_confirm()


class SaleOrder(models.Model):
    _inherit = "sale.order"

    user_id = fields.Many2one(
        help="Salesperson responsible for this quotation/order.",
    )
    company_currency_id = fields.Many2one(
        "res.currency",
        string="Company Currency",
        related="company_id.currency_id",
        readonly=True,
    )
    partner_credit_limit = fields.Float(
        string="Credit Limit",
        compute="_compute_partner_credit_summary",
        digits="Product Price",
        help="Credit limit specific to this customer.",
    )
    partner_outstanding_balance = fields.Monetary(
        string="Outstanding Balance",
        compute="_compute_partner_credit_summary",
        currency_field="company_currency_id",
    )
    show_customer_credit_warning = fields.Boolean(compute="_compute_customer_credit_limit_warning")
    customer_credit_limit_warning = fields.Text(compute="_compute_customer_credit_limit_warning")

    @api.depends("partner_id", "company_id", "state")
    def _compute_partner_credit_summary(self):
        for order in self:
            if not order.partner_id:
                order.partner_credit_limit = 0.0
                order.partner_outstanding_balance = 0.0
                continue
            comp = order.company_id or self.env.company
            comm = order.partner_id.commercial_partner_id.sudo().with_company(comp)
            comm.invalidate_recordset(["credit", "credit_limit"])
            order.partner_credit_limit = (
                comm.credit_limit or 0.0
            ) if comm.use_partner_credit_limit else 0.0
            order.partner_outstanding_balance = comm.credit or 0.0

    def _get_customer_credit_evaluation(self):
        self.ensure_one()
        if not self.partner_id or self.state in ("sale", "cancel"):
            return {"exceeded": False, "policy": "block"}
        comp = self.company_id or self.env.company
        amt = self.amount_total
        if self.currency_id and self.currency_id != comp.currency_id:
            dt = self.date_order.date() if self.date_order else fields.Date.context_today(self)
            amt = self.currency_id._convert(amt, comp.currency_id, comp, dt)
        return self.partner_id._evaluate_customer_credit_limit(comp, additional_amount=amt)

    @api.depends("partner_id", "amount_total", "currency_id", "company_id", "state")
    def _compute_customer_credit_limit_warning(self):
        for order in self:
            res = order._get_customer_credit_evaluation()
            order.show_customer_credit_warning = bool(res.get("exceeded"))
            order.customer_credit_limit_warning = _format_limit_message("Customer", res) if res.get("exceeded") else False

    def action_confirm(self):
        for order in self:
            res = order._get_customer_credit_evaluation()
            if res.get("exceeded") and res.get("policy") == "block":
                raise ValidationError(_format_limit_message("Customer", res))
        return super().action_confirm()


class AccountMove(models.Model):
    _inherit = "account.move"

    show_vendor_credit_warning = fields.Boolean(compute="_compute_credit_limit_warnings")
    vendor_credit_warning = fields.Text(compute="_compute_credit_limit_warnings")
    show_customer_credit_warning = fields.Boolean(compute="_compute_credit_limit_warnings")
    customer_credit_limit_warning = fields.Text(compute="_compute_credit_limit_warnings")

    def _get_move_credit_evaluation(self):
        self.ensure_one()
        if not self.partner_id or self.state != "draft":
            return None, {"exceeded": False, "policy": "block"}
        comp = self.company_id or self.env.company
        amt = self.amount_total
        if self.currency_id and self.currency_id != comp.currency_id:
            dt = self.invoice_date or self.date or fields.Date.context_today(self)
            amt = self.currency_id._convert(amt, comp.currency_id, comp, dt)

        if self.move_type == "in_invoice":
            return "Vendor", self.partner_id._evaluate_vendor_credit_limit(
                comp, additional_amount=amt, exclude_bill=self
            )
        if self.move_type == "out_invoice":
            excl_so_amt = self.sudo()._get_partner_credit_warning_exclude_amount()
            return "Customer", self.partner_id._evaluate_customer_credit_limit(
                comp, additional_amount=amt, exclude_open_amount=excl_so_amt
            )
        return None, {"exceeded": False, "policy": "block"}

    @api.depends(
        "partner_id",
        "move_type",
        "state",
        "amount_total",
        "currency_id",
        "company_id",
        "invoice_line_ids.purchase_line_id",
        "invoice_line_ids.sale_line_ids",
    )
    def _compute_credit_limit_warnings(self):
        for move in self:
            kind, res = move._get_move_credit_evaluation()
            exceeded = bool(res.get("exceeded"))
            move.show_vendor_credit_warning = kind == "Vendor" and exceeded
            move.vendor_credit_warning = _format_limit_message("Vendor", res) if (kind == "Vendor" and exceeded) else False
            move.show_customer_credit_warning = kind == "Customer" and exceeded
            move.customer_credit_limit_warning = _format_limit_message("Customer", res) if (kind == "Customer" and exceeded) else False

    def action_post(self):
        for move in self:
            kind, res = move._get_move_credit_evaluation()
            if kind and res.get("exceeded") and res.get("policy") == "block":
                raise ValidationError(_format_limit_message(kind, res))
        return super().action_post()
