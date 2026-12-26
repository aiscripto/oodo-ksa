from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def _normalize_vat(vat_val):
    return "".join((vat_val or "").split()).upper()


def _format_vat_conflict_lines(conflicts):
    lines = []
    for p in conflicts:
        kind = _("Company") if p.is_company else _("Individual")
        roles = []
        if p.is_customer:
            roles.append(_("Customer"))
        if p.is_vendor:
            roles.append(_("Vendor"))
        role_str = "/".join(roles) if roles else _("Contact")
        status_str = "" if p.active else _(" [Archived]")
        parent_str = _(" (under %s)", p.parent_id.name) if (not p.is_company and p.parent_id) else ""
        lines.append(f"- {p.name}{parent_str} [{kind} - {role_str}]{status_str} (VAT: {p.vat})")
    return "\n".join(lines)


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

    def _find_duplicate_vat_partners(self, vat_val=None):
        self.ensure_one()
        norm = _normalize_vat(vat_val if vat_val is not None else self.vat)
        if not norm:
            return self.env["res.partner"]
        own_id = self._origin.id or (self.id if isinstance(self.id, int) else False)
        if self.parent_id:
            own_comm_id = (self.parent_id.commercial_partner_id or self.parent_id).id
        elif self.commercial_partner_id and isinstance(self.commercial_partner_id.id, int):
            own_comm_id = self.commercial_partner_id.id
        else:
            own_comm_id = own_id

        candidates = self.env["res.partner"].sudo().with_context(active_test=False).search([
            ("vat", "!=", False),
        ])
        conflicts = self.env["res.partner"]
        for other in candidates:
            if own_id and other.id == own_id:
                continue
            if own_comm_id and other.commercial_partner_id.id == own_comm_id:
                continue
            if self.company_id and other.company_id and self.company_id != other.company_id:
                continue
            if _normalize_vat(other.vat) == norm:
                conflicts |= other
        return conflicts

    @api.onchange("vat")
    def _onchange_vat_duplicate_warning(self):
        for partner in self:
            if not partner.vat:
                continue
            conflicts = partner._find_duplicate_vat_partners()
            if conflicts:
                return {
                    "warning": {
                        "title": _("Duplicate VAT Number"),
                        "message": _(
                            "VAT Number '%(vat)s' is already assigned to:\n%(holders)s",
                            vat=partner.vat.strip(),
                            holders=_format_vat_conflict_lines(conflicts),
                        ),
                    }
                }

    @api.constrains("vat", "parent_id")
    def _check_unique_vat_number(self):
        for partner in self:
            if not partner.vat:
                continue
            conflicts = partner._find_duplicate_vat_partners()
            if conflicts:
                raise ValidationError(_(
                    "Duplicate VAT Number: '%(vat)s' is already assigned to:\n%(holders)s",
                    vat=partner.vat.strip(),
                    holders=_format_vat_conflict_lines(conflicts),
                ))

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
