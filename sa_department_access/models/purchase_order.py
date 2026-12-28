from odoo import api, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    @api.model
    def _get_picking_type(self, company_id):
        user = self.env.user.sudo()
        if user.restrict_department_access:
            company = self.env["res.company"].browse(company_id)
            wh = user.with_company(company).property_warehouse_id
            if wh and wh.company_id.id == company_id and (
                not user.allowed_warehouse_ids or wh in user.allowed_warehouse_ids
            ) and wh.in_type_id:
                return wh.in_type_id
            allowed_wh = user.allowed_warehouse_ids.filtered(
                lambda w: w.company_id.id == company_id and w.in_type_id
            )[:1]
            if allowed_wh:
                return allowed_wh.in_type_id
        return super()._get_picking_type(company_id)

    @api.onchange("picking_type_id")
    def _onchange_prevent_clear_picking_type(self):
        for order in self:
            if not order.picking_type_id:
                fallback = order._origin.picking_type_id or order._default_picking_type()
                if fallback:
                    order.picking_type_id = fallback

    def write(self, vals):
        if "picking_type_id" in vals and not vals["picking_type_id"]:
            clean_vals = {k: v for k, v in vals.items() if k != "picking_type_id"}
            if not clean_vals:
                return True
            return super().write(clean_vals)
        return super().write(vals)
