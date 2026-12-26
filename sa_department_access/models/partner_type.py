from odoo import api, fields, models


class ResPartnerRoleBits(models.Model):
    _inherit = "res.partner"

    def _default_is_customer(self):
        ctx = self.env.context
        return bool(
            ctx.get("default_is_customer")
            or (ctx.get("default_customer_rank") or 0) > 0
            or ctx.get("res_partner_search_mode") == "customer"
        )

    def _default_is_vendor(self):
        ctx = self.env.context
        return bool(
            ctx.get("default_is_vendor")
            or (ctx.get("default_supplier_rank") or 0) > 0
            or ctx.get("res_partner_search_mode") == "supplier"
        )

    is_customer = fields.Boolean(
        string="Is Customer",
        compute="_compute_partner_role_bits",
        inverse="_inverse_is_customer",
        default=_default_is_customer,
        store=True,
        help="Show this contact as a Customer in Sales Orders and Customer Invoices.",
    )
    is_vendor = fields.Boolean(
        string="Is Vendor",
        compute="_compute_partner_role_bits",
        inverse="_inverse_is_vendor",
        default=_default_is_vendor,
        store=True,
        help="Show this contact as a Vendor in Purchase Orders and Vendor Bills.",
    )

    @api.depends("customer_rank", "supplier_rank")
    def _compute_partner_role_bits(self):
        for partner in self:
            partner.is_customer = (partner.customer_rank or 0) > 0
            partner.is_vendor = (partner.supplier_rank or 0) > 0

    def _inverse_is_customer(self):
        for partner in self:
            if partner.is_customer and (partner.customer_rank or 0) <= 0:
                partner.customer_rank = 1
            elif not partner.is_customer and (partner.customer_rank or 0) > 0:
                partner.customer_rank = 0

    def _inverse_is_vendor(self):
        for partner in self:
            if partner.is_vendor and (partner.supplier_rank or 0) <= 0:
                partner.supplier_rank = 1
            elif not partner.is_vendor and (partner.supplier_rank or 0) > 0:
                partner.supplier_rank = 0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("is_customer") and not vals.get("customer_rank"):
                vals["customer_rank"] = 1
            elif (vals.get("customer_rank") or 0) > 0 and "is_customer" not in vals:
                vals["is_customer"] = True
            if vals.get("is_vendor") and not vals.get("supplier_rank"):
                vals["supplier_rank"] = 1
            elif (vals.get("supplier_rank") or 0) > 0 and "is_vendor" not in vals:
                vals["is_vendor"] = True
        return super().create(vals_list)


class SaleOrderPartnerFilter(models.Model):
    _inherit = "sale.order"

    partner_id = fields.Many2one(
        domain="[('commercial_partner_id.is_customer', '=', True)]",
    )


class PurchaseOrderPartnerFilter(models.Model):
    _inherit = "purchase.order"

    partner_id = fields.Many2one(
        domain="[('commercial_partner_id.is_vendor', '=', True)]",
    )


class AccountPaymentPartnerFilter(models.Model):
    _inherit = "account.payment"

    partner_id = fields.Many2one(
        domain="[('commercial_partner_id.is_customer', '=?', True if partner_type == 'customer' else None), ('commercial_partner_id.is_vendor', '=?', True if partner_type == 'supplier' else None), '|', ('parent_id', '=', False), ('is_company', '=', True)]",
    )


class ProductSupplierInfoPartnerFilter(models.Model):
    _inherit = "product.supplierinfo"

    partner_id = fields.Many2one(
        domain="[('commercial_partner_id.is_vendor', '=', True)]",
    )
