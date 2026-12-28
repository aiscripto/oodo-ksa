from odoo import api, fields, models
from odoo.tools import SQL


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _convert_line_rate(
        self,
        price_unit,
        discount,
        src_uom,
        target_uom,
        src_currency,
        target_currency,
        company,
        rate_date=False,
    ):
        """Normalize a net unit price into the target UoM and currency."""
        self.ensure_one()
        rate = price_unit * (1.0 - (discount or 0.0) / 100.0)
        if src_uom and target_uom and src_uom != target_uom and src_uom.category_id == target_uom.category_id:
            rate = src_uom._compute_price(rate, target_uom)
        if src_currency and target_currency and src_currency != target_currency:
            rate = src_currency._convert(
                rate,
                target_currency,
                company,
                rate_date or fields.Date.context_today(self),
            )
        return rate

    def _find_latest_purchase_candidate(
        self, company, partner=False, exclude_po_id=False, exclude_move_id=False
    ):
        """Return candidate tuple for newest confirmed Purchase Order or posted Vendor Bill."""
        self.ensure_one()
        po_domain = [
            ("company_id", "=", company.id),
            ("product_id", "=", self.id),
            ("state", "in", ("purchase", "done")),
            ("product_qty", ">", 0.0),
            ("price_unit", ">", 0.0),
            ("display_type", "=", False),
        ]
        bill_domain = [
            ("company_id", "=", company.id),
            ("product_id", "=", self.id),
            ("move_id.move_type", "=", "in_invoice"),
            ("move_id.state", "=", "posted"),
            ("display_type", "=", "product"),
            ("quantity", ">", 0.0),
            ("price_unit", ">", 0.0),
        ]
        if exclude_po_id:
            po_domain.append(("order_id", "!=", exclude_po_id))
        if exclude_move_id:
            bill_domain.append(("move_id", "!=", exclude_move_id))
        if partner:
            po_domain.append(("partner_id", "=", partner.id))
            bill_domain.append(("move_id.partner_id", "=", partner.id))

        po_line = self.env["purchase.order.line"].sudo().search(
            po_domain, order="date_approve desc, id desc", limit=1
        )
        bill_line = self.env["account.move.line"].sudo().search(
            bill_domain, order="date desc, id desc", limit=1
        )

        candidates = []
        if po_line:
            po_dt = fields.Date.to_date(po_line.order_id.date_approve or po_line.order_id.date_order)
            candidates.append((
                po_dt or fields.Date.today(),
                0,
                po_line.id,
                po_line.price_unit,
                po_line.discount,
                po_line.product_uom,
                po_line.currency_id,
            ))
        if bill_line:
            bill_dt = fields.Date.to_date(bill_line.move_id.invoice_date or bill_line.date)
            candidates.append((
                bill_dt or fields.Date.today(),
                1,
                bill_line.id,
                bill_line.price_unit,
                bill_line.discount,
                bill_line.product_uom_id,
                bill_line.currency_id,
            ))
        if not candidates:
            return None
        return max(candidates, key=lambda c: (c[0], c[1], c[2]))

    def _find_latest_sale_candidate(
        self, company, partner=False, exclude_so_id=False, exclude_move_id=False
    ):
        """Return candidate tuple for newest posted Customer Invoice or confirmed Sale Order."""
        self.ensure_one()
        so_domain = [
            ("company_id", "=", company.id),
            ("product_id", "=", self.id),
            ("state", "=", "sale"),
            ("product_uom_qty", ">", 0.0),
            ("price_unit", ">", 0.0),
            ("display_type", "=", False),
        ]
        inv_domain = [
            ("company_id", "=", company.id),
            ("product_id", "=", self.id),
            ("move_id.move_type", "=", "out_invoice"),
            ("move_id.state", "=", "posted"),
            ("display_type", "=", "product"),
            ("quantity", ">", 0.0),
            ("price_unit", ">", 0.0),
        ]
        if exclude_so_id:
            so_domain.append(("order_id", "!=", exclude_so_id))
        if exclude_move_id:
            inv_domain.append(("move_id", "!=", exclude_move_id))
        if partner:
            comm = partner.commercial_partner_id
            so_domain.append(("order_id.partner_id.commercial_partner_id", "=", comm.id))
            inv_domain.append(("move_id.commercial_partner_id", "=", comm.id))

        so_line = self.env["sale.order.line"].sudo().search(
            so_domain, order="id desc", limit=1
        )
        inv_line = self.env["account.move.line"].sudo().search(
            inv_domain, order="date desc, id desc", limit=1
        )

        candidates = []
        if so_line:
            so_dt = fields.Date.to_date(so_line.order_id.date_order)
            candidates.append((
                so_dt or fields.Date.today(),
                0,
                so_line.id,
                so_line.price_unit,
                so_line.discount,
                so_line.product_uom,
                so_line.currency_id,
            ))
        if inv_line:
            inv_dt = fields.Date.to_date(inv_line.move_id.invoice_date or inv_line.date)
            candidates.append((
                inv_dt or fields.Date.today(),
                1,
                inv_line.id,
                inv_line.price_unit,
                inv_line.discount,
                inv_line.product_uom_id,
                inv_line.currency_id,
            ))
        if not candidates:
            return None
        return max(candidates, key=lambda c: (c[0], c[1], c[2]))

    def _get_last_purchase_rate(
        self,
        partner=False,
        target_uom=False,
        target_currency=False,
        company=False,
        rate_date=False,
        exclude_po_id=False,
        exclude_move_id=False,
    ):
        """Compute net last purchase unit rate converted to target UoM and currency."""
        self.ensure_one()
        company = company or self.env.company
        target_currency = target_currency or company.currency_id

        cand = None
        if partner:
            cand = self._find_latest_purchase_candidate(
                company, partner=partner, exclude_po_id=exclude_po_id, exclude_move_id=exclude_move_id
            )
        if not cand:
            cand = self._find_latest_purchase_candidate(
                company, partner=False, exclude_po_id=exclude_po_id, exclude_move_id=exclude_move_id
            )
        if not cand:
            return 0.0

        _dt, _rank, _lid, price_unit, discount, src_uom, src_currency = cand
        return self._convert_line_rate(
            price_unit, discount, src_uom, target_uom, src_currency, target_currency, company, rate_date
        )

    def _get_last_sale_rate(
        self,
        partner=False,
        target_uom=False,
        target_currency=False,
        company=False,
        rate_date=False,
        exclude_so_id=False,
        exclude_move_id=False,
    ):
        """Compute net last sale unit rate (customer-specific first, fallback across company)."""
        self.ensure_one()
        company = company or self.env.company
        target_currency = target_currency or company.currency_id

        cand = None
        if partner:
            cand = self._find_latest_sale_candidate(
                company, partner=partner, exclude_so_id=exclude_so_id, exclude_move_id=exclude_move_id
            )
        if not cand:
            cand = self._find_latest_sale_candidate(
                company, partner=False, exclude_so_id=exclude_so_id, exclude_move_id=exclude_move_id
            )
        if not cand:
            return 0.0

        _dt, _rank, _lid, price_unit, discount, src_uom, src_currency = cand
        return self._convert_line_rate(
            price_unit, discount, src_uom, target_uom, src_currency, target_currency, company, rate_date
        )

    def _get_converted_standard_price(
        self,
        company=False,
        target_uom=False,
        target_currency=False,
        rate_date=False,
    ):
        """Return product standard_price (AVCO) converted to target UoM and currency."""
        self.ensure_one()
        company = company or self.env.company
        cost = self.sudo().with_company(company).standard_price or 0.0
        prod_uom = self.uom_id
        if prod_uom and target_uom and prod_uom != target_uom and prod_uom.category_id == target_uom.category_id:
            cost = prod_uom._compute_price(cost, target_uom)
        target_currency = target_currency or company.currency_id
        if company.currency_id and target_currency and company.currency_id != target_currency:
            cost = company.currency_id._convert(
                cost,
                target_currency,
                company,
                rate_date or fields.Date.context_today(self),
            )
        return cost


def _assign_line_gross_and_tax(lines):
    """Populate per-line Gross Amt (Excl. VAT) and Tax Amt across order/invoice lines."""
    for line in lines:
        if line.display_type in ("line_section", "line_note", "payment_term", "cogs"):
            line.line_gross_amount = 0.0
            line.line_tax_amount = 0.0
            continue
        gross = line.price_subtotal or 0.0
        total = line.price_total or 0.0
        diff = total - gross
        currency = line.currency_id
        line.line_gross_amount = gross
        line.line_tax_amount = currency.round(diff) if currency else diff


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    last_purchase_rate = fields.Float(
        string="LPR",
        compute="_compute_last_purchase_rate",
        digits="Product Price",
    )
    last_sale_rate = fields.Float(
        string="LSR",
        compute="_compute_last_sale_rate",
        digits="Product Price",
    )
    line_cost = fields.Float(
        string="Cost",
        compute="_compute_line_cost_and_margin",
        digits="Product Price",
    )
    line_margin_percent = fields.Float(
        string="MR %",
        compute="_compute_line_cost_and_margin",
        digits=(16, 4),
    )
    line_gross_amount = fields.Monetary(
        string="Gross Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )
    line_tax_amount = fields.Monetary(
        string="Tax Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )

    @api.depends("price_subtotal", "price_total", "display_type", "currency_id")
    def _compute_line_gross_and_tax(self):
        _assign_line_gross_and_tax(self)

    @api.depends(
        "product_id",
        "product_uom_id",
        "quantity",
        "price_subtotal",
        "move_id.move_type",
        "move_id.currency_id",
        "move_id.company_id",
        "move_id.invoice_date",
        "move_id.date",
        "display_type",
    )
    def _compute_line_cost_and_margin(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note", "payment_term", "cogs"):
                line.line_cost = 0.0
                line.line_margin_percent = 0.0
                continue
            move = line.move_id
            company = move.company_id or self.env.company
            cost = line.product_id.sudo()._get_converted_standard_price(
                company=company,
                target_uom=line.product_uom_id or line.product_id.uom_id,
                target_currency=move.currency_id or company.currency_id,
                rate_date=move.invoice_date or move.date,
            )
            line.line_cost = cost
            if move.is_sale_document(include_receipts=True) and line.price_subtotal:
                margin_amt = line.price_subtotal - (cost * line.quantity)
                line.line_margin_percent = margin_amt / line.price_subtotal
            else:
                line.line_margin_percent = 0.0

    @api.depends(
        "product_id",
        "product_uom_id",
        "move_id.partner_id",
        "move_id.currency_id",
        "move_id.company_id",
        "move_id.invoice_date",
        "display_type",
    )
    def _compute_last_purchase_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note", "payment_term", "cogs"):
                line.last_purchase_rate = 0.0
                continue
            move = line.move_id
            partner = move.partner_id if move.is_purchase_document(include_receipts=True) else False
            excl_id = move.id if isinstance(move.id, int) else False
            line.last_purchase_rate = line.product_id.sudo()._get_last_purchase_rate(
                partner=partner,
                target_uom=line.product_uom_id or line.product_id.uom_id,
                target_currency=move.currency_id or move.company_id.currency_id,
                company=move.company_id,
                rate_date=move.invoice_date or move.date,
                exclude_move_id=excl_id,
            )

    @api.depends(
        "product_id",
        "product_uom_id",
        "move_id.partner_id",
        "move_id.currency_id",
        "move_id.company_id",
        "move_id.invoice_date",
        "display_type",
    )
    def _compute_last_sale_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note", "payment_term", "cogs"):
                line.last_sale_rate = 0.0
                continue
            move = line.move_id
            partner = move.partner_id if move.is_sale_document(include_receipts=True) else False
            excl_id = move.id if isinstance(move.id, int) else False
            line.last_sale_rate = line.product_id.sudo()._get_last_sale_rate(
                partner=partner,
                target_uom=line.product_uom_id or line.product_id.uom_id,
                target_currency=move.currency_id or move.company_id.currency_id,
                company=move.company_id,
                rate_date=move.invoice_date or move.date,
                exclude_move_id=excl_id,
            )

    @api.depends("product_id", "product_uom_id")
    def _compute_price_unit(self):
        super()._compute_price_unit()
        for line in self:
            move = line.move_id
            if (
                not line.product_id
                or line.display_type in ("line_section", "line_note")
                or line.is_imported
                or move.move_type != "in_refund"
                or move.reversed_entry_id
                or getattr(line, "purchase_line_id", False)
            ):
                continue
            excl_id = move.id if isinstance(move.id, int) else False
            rate = line.product_id.sudo()._get_last_purchase_rate(
                partner=move.partner_id,
                target_uom=line.product_uom_id or line.product_id.uom_id,
                target_currency=move.currency_id or move.company_id.currency_id,
                company=move.company_id,
                rate_date=move.invoice_date or move.date,
                exclude_move_id=excl_id,
            )
            if rate > 0.0:
                line.price_unit = rate


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    last_purchase_rate = fields.Float(
        string="LPR",
        compute="_compute_last_purchase_rate",
        digits="Product Price",
    )
    last_sale_rate = fields.Float(
        string="LSR",
        compute="_compute_last_sale_rate",
        digits="Product Price",
    )
    line_cost = fields.Float(
        string="Cost",
        compute="_compute_line_cost",
        digits="Product Price",
    )
    line_gross_amount = fields.Monetary(
        string="Gross Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )
    line_tax_amount = fields.Monetary(
        string="Tax Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )

    @api.depends("price_subtotal", "price_total", "display_type", "currency_id")
    def _compute_line_gross_and_tax(self):
        _assign_line_gross_and_tax(self)

    @api.depends(
        "product_id",
        "product_uom",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_line_cost(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.line_cost = 0.0
                continue
            order = line.order_id
            company = order.company_id or self.env.company
            line.line_cost = line.product_id.sudo()._get_converted_standard_price(
                company=company,
                target_uom=line.product_uom or line.product_id.uom_po_id,
                target_currency=order.currency_id or company.currency_id,
                rate_date=order.date_order.date() if order.date_order else False,
            )

    @api.depends(
        "product_id",
        "product_uom",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_last_sale_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.last_sale_rate = 0.0
                continue
            order = line.order_id
            line.last_sale_rate = line.product_id.sudo()._get_last_sale_rate(
                partner=False,
                target_uom=line.product_uom or line.product_id.uom_po_id,
                target_currency=order.currency_id or order.company_id.currency_id,
                company=order.company_id,
                rate_date=order.date_order.date() if order.date_order else False,
            )

    @api.depends(
        "product_id",
        "product_uom",
        "order_id.partner_id",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_last_purchase_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.last_purchase_rate = 0.0
                continue
            order = line.order_id
            excl_id = order.id if isinstance(order.id, int) else False
            line.last_purchase_rate = line.product_id.sudo()._get_last_purchase_rate(
                partner=order.partner_id,
                target_uom=line.product_uom or line.product_id.uom_po_id,
                target_currency=order.currency_id or order.company_id.currency_id,
                company=order.company_id,
                rate_date=order.date_order.date() if order.date_order else False,
                exclude_po_id=excl_id,
            )


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    last_purchase_rate = fields.Float(
        string="LPR",
        compute="_compute_last_purchase_rate",
        digits="Product Price",
    )
    last_sale_rate = fields.Float(
        string="LSR",
        compute="_compute_last_sale_rate",
        digits="Product Price",
    )
    line_cost = fields.Float(
        string="Cost",
        compute="_compute_line_cost_and_margin",
        digits="Product Price",
    )
    line_margin_percent = fields.Float(
        string="MR %",
        compute="_compute_line_cost_and_margin",
        digits=(16, 4),
    )
    line_gross_amount = fields.Monetary(
        string="Gross Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )
    line_tax_amount = fields.Monetary(
        string="Tax Amt",
        compute="_compute_line_gross_and_tax",
        currency_field="currency_id",
    )

    @api.depends("price_subtotal", "price_total", "display_type", "currency_id")
    def _compute_line_gross_and_tax(self):
        _assign_line_gross_and_tax(self)

    @api.depends(
        "product_id",
        "product_uom",
        "product_uom_qty",
        "price_subtotal",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_line_cost_and_margin(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.line_cost = 0.0
                line.line_margin_percent = 0.0
                continue
            order = line.order_id
            company = order.company_id or self.env.company
            cost = line.product_id.sudo()._get_converted_standard_price(
                company=company,
                target_uom=line.product_uom or line.product_id.uom_id,
                target_currency=order.currency_id or company.currency_id,
                rate_date=order.date_order.date() if order.date_order else False,
            )
            line.line_cost = cost
            if line.price_subtotal:
                margin_amt = line.price_subtotal - (cost * line.product_uom_qty)
                line.line_margin_percent = margin_amt / line.price_subtotal
            else:
                line.line_margin_percent = 0.0

    @api.depends(
        "product_id",
        "product_uom",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_last_purchase_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.last_purchase_rate = 0.0
                continue
            order = line.order_id
            line.last_purchase_rate = line.product_id.sudo()._get_last_purchase_rate(
                partner=False,
                target_uom=line.product_uom or line.product_id.uom_id,
                target_currency=order.currency_id or order.company_id.currency_id,
                company=order.company_id,
                rate_date=order.date_order.date() if order.date_order else False,
            )

    @api.depends(
        "product_id",
        "product_uom",
        "order_id.partner_id",
        "order_id.currency_id",
        "order_id.company_id",
        "order_id.date_order",
        "display_type",
    )
    def _compute_last_sale_rate(self):
        for line in self:
            if not line.product_id or line.display_type in ("line_section", "line_note"):
                line.last_sale_rate = 0.0
                continue
            order = line.order_id
            excl_id = order.id if isinstance(order.id, int) else False
            line.last_sale_rate = line.product_id.sudo()._get_last_sale_rate(
                partner=order.partner_id,
                target_uom=line.product_uom or line.product_id.uom_id,
                target_currency=order.currency_id or order.company_id.currency_id,
                company=order.company_id,
                rate_date=order.date_order.date() if order.date_order else False,
                exclude_so_id=excl_id,
            )


class StockReturnPickingLine(models.TransientModel):
    _inherit = "stock.return.picking.line"

    last_purchase_rate = fields.Float(
        string="LPR",
        compute="_compute_last_purchase_rate",
        digits="Product Price",
    )

    @api.depends("product_id", "uom_id", "wizard_id.picking_id", "wizard_id.company_id")
    def _compute_last_purchase_rate(self):
        for line in self:
            if not line.product_id:
                line.last_purchase_rate = 0.0
                continue
            picking = line.wizard_id.picking_id
            company = line.wizard_id.company_id or picking.company_id or self.env.company
            partner = picking.partner_id if picking.picking_type_id.code == "incoming" else False
            line.last_purchase_rate = line.product_id.sudo()._get_last_purchase_rate(
                partner=partner,
                target_uom=line.uom_id or line.product_id.uom_id,
                target_currency=company.currency_id,
                company=company,
            )


class SaleReport(models.Model):
    _inherit = "sale.report"

    tax_amount = fields.Monetary(string="Tax Amt", readonly=True)

    def _select_additional_fields(self):
        res = super()._select_additional_fields()
        res["tax_amount"] = f"""
            CASE WHEN l.product_id IS NOT NULL THEN SUM((l.price_total - l.price_subtotal)
                / {self._case_value_or_one('s.currency_rate')}
                * {self._case_value_or_one('account_currency_table.rate')}
                ) ELSE 0
            END"""
        return res


class PurchaseReport(models.Model):
    _inherit = "purchase.report"

    tax_amount = fields.Float(string="Tax Amt", readonly=True)

    def _select(self) -> SQL:
        return SQL(
            """
            %s,
            sum((l.price_total - l.price_subtotal) / COALESCE(po.currency_rate, 1.0))::decimal(16,2) * account_currency_table.rate as tax_amount
            """,
            super()._select(),
        )


class AccountInvoiceReport(models.Model):
    _inherit = "account.invoice.report"

    tax_amount = fields.Float(string="Tax Amt", readonly=True)

    @api.model
    def _select(self) -> SQL:
        return SQL(
            """
            %s,
            (line.price_total - line.price_subtotal) * (CASE WHEN move.move_type IN ('in_invoice','out_refund','in_receipt') THEN -1 ELSE 1 END)
                AS tax_amount
            """,
            super()._select(),
        )
