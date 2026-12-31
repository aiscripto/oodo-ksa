from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_restricted_user_warehouse(self, company):
        user = self.env.user.sudo()
        if not user.restrict_department_access:
            return self.env["stock.warehouse"]
        wh = user.with_company(company).property_warehouse_id
        if wh and wh.company_id == company and (not user.allowed_warehouse_ids or wh in user.allowed_warehouse_ids):
            return wh
        return user.allowed_warehouse_ids.filtered(lambda w: w.company_id == company)[:1]

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        user = self.env.user.sudo()
        comp_id = res.get("company_id") or self.env.company.id
        comp = self.env["res.company"].browse(comp_id)
        if "warehouse_id" in fields_list:
            wh = self._get_restricted_user_warehouse(comp) or (
                not res.get("warehouse_id")
                and (user.with_company(comp).property_warehouse_id or user.allowed_warehouse_ids.filtered(lambda w: w.company_id.id == comp_id)[:1])
            )
            if wh:
                res["warehouse_id"] = wh.id
        fp = user.department_fiscal_position_id
        if not fp and res.get("warehouse_id"):
            fp = self.env["stock.warehouse"].sudo().browse(res["warehouse_id"]).department_fiscal_position_id
        if "fiscal_position_id" in fields_list and fp and (not fp.company_id or fp.company_id.id == comp_id):
            res["fiscal_position_id"] = fp.id
        return res

    @api.depends("partner_id")
    def _compute_user_id(self):
        super()._compute_user_id()
        user = self.env.user
        if user.sudo().restrict_department_access:
            for order in self:
                if order.state in ("draft", "sent") or not order.ids:
                    order.user_id = user

    def _compute_warehouse_id(self):
        super()._compute_warehouse_id()
        user = self.env.user.sudo()
        if user.restrict_department_access:
            for order in self:
                if order.state in ("draft", "sent") or not order.ids:
                    wh = order._get_restricted_user_warehouse(order.company_id)
                    if wh:
                        order.warehouse_id = wh

    @api.depends("partner_shipping_id", "partner_id", "company_id", "user_id", "warehouse_id")
    def _compute_fiscal_position_id(self):
        super()._compute_fiscal_position_id()
        for order in self:
            salesperson = (order.user_id or self.env.user).sudo()
            fp = salesperson.department_fiscal_position_id or order.warehouse_id.sudo().department_fiscal_position_id
            if fp and (not fp.company_id or fp.company_id == order.company_id):
                order.fiscal_position_id = fp

    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        if not invoice_vals.get("invoice_date"):
            invoice_vals["invoice_date"] = (
                fields.Date.context_today(self, timestamp=self.date_order)
                if self.date_order
                else fields.Date.context_today(self)
            )
        return invoice_vals

    @api.onchange("partner_shipping_id")
    def _onchange_prevent_clear_partner_shipping(self):
        for order in self:
            if not order.partner_shipping_id and order.partner_id:
                order.partner_shipping_id = order._origin.partner_shipping_id or order.partner_id

    def write(self, vals):
        if "partner_shipping_id" in vals and not vals["partner_shipping_id"] and "partner_id" not in vals:
            guarded = self.filtered("partner_id")
            others = self - guarded
            res = True
            if guarded:
                clean_vals = {k: v for k, v in vals.items() if k != "partner_shipping_id"}
                if clean_vals:
                    res = super(SaleOrder, guarded).write(clean_vals)
            if others:
                res = super(SaleOrder, others).write(vals) and res
            return res
        return super().write(vals)


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.depends("route_id", "order_id.warehouse_id", "product_packaging_id", "product_id")
    def _compute_warehouse_id(self):
        super()._compute_warehouse_id()
        user = self.env.user.sudo()
        if user.restrict_department_access and user.allowed_warehouse_ids:
            for line in self:
                if line.warehouse_id and line.warehouse_id not in user.allowed_warehouse_ids:
                    line.warehouse_id = line.order_id.warehouse_id

    @api.depends("product_id", "order_id.user_id", "order_id.warehouse_id")
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            if not line.analytic_distribution and not line.display_type:
                salesperson = line.order_id.user_id or self.env.user
                dist = salesperson._get_department_analytic_distribution(
                    line.company_id,
                    warehouse=line.order_id.warehouse_id,
                )
                if dist:
                    line.analytic_distribution = dist
