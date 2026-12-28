from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_repr


class ResCompany(models.Model):
    _inherit = "res.company"

    purchase_discount_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Purchase Discount Product",
        check_company=True,
    )


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def action_open_discount_wizard(self):
        self.ensure_one()
        return {
            "name": _("Discount"),
            "type": "ir.actions.act_window",
            "res_model": "sa.purchase.order.discount",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_purchase_order_id": self.id,
            },
        }


class PurchaseOrderDiscount(models.TransientModel):
    _name = "sa.purchase.order.discount"
    _description = "Purchase Discount Wizard"

    purchase_order_id = fields.Many2one(
        comodel_name="purchase.order",
        default=lambda self: self.env.context.get("active_id"),
        required=True,
    )
    company_id = fields.Many2one(related="purchase_order_id.company_id")
    currency_id = fields.Many2one(related="purchase_order_id.currency_id")
    discount_amount = fields.Monetary(string="Amount")
    discount_percentage = fields.Float(string="Percentage")
    discount_type = fields.Selection(
        selection=[
            ("po_discount", "Global Discount"),
            ("pol_discount", "On All Order Lines"),
            ("amount", "Fixed Amount"),
        ],
        default="po_discount",
        required=True,
    )

    @api.constrains("discount_type", "discount_percentage", "discount_amount")
    def _check_discount_amount(self):
        for wizard in self:
            if wizard.discount_type in ("pol_discount", "po_discount") and not (
                0.0 <= wizard.discount_percentage <= 1.0
            ):
                raise ValidationError(_("Discount percentage must be between 0% and 100%."))
            if wizard.discount_type == "amount" and wizard.discount_amount < 0.0:
                raise ValidationError(_("Discount amount cannot be negative."))

    def _prepare_discount_product_values(self):
        self.ensure_one()
        return {
            "name": _("Purchase Discount"),
            "type": "service",
            "is_storable": False,
            "purchase_method": "purchase",
            "sale_ok": False,
            "purchase_ok": True,
            "list_price": 0.0,
            "standard_price": 0.0,
            "company_id": self.company_id.id,
            "taxes_id": [Command.clear()],
            "supplier_taxes_id": [Command.clear()],
        }

    def _get_discount_product(self):
        self.ensure_one()
        discount_product = self.company_id.purchase_discount_product_id
        if discount_product:
            return discount_product
        self.purchase_order_id.check_access("write")
        product_model = self.env["product.product"].sudo()
        existing = product_model.search(
            [
                ("name", "=", _("Purchase Discount")),
                ("type", "=", "service"),
                ("company_id", "in", (self.company_id.id, False)),
            ],
            limit=1,
        )
        if not existing:
            existing = product_model.create(self._prepare_discount_product_values())
        self.company_id.sudo().purchase_discount_product_id = existing.id
        return existing

    def _prepare_discount_line_values(self, product, amount, taxes, description=None):
        self.ensure_one()
        vals = {
            "order_id": self.purchase_order_id.id,
            "product_id": product.id,
            "product_qty": 1.0,
            "product_uom": product.uom_po_id.id or product.uom_id.id,
            "sequence": 999,
            "price_unit": -amount,
            "discount": 0.0,
            "taxes_id": [Command.set(taxes.ids)],
        }
        if description:
            vals["name"] = description
        return vals

    def _create_discount_lines(self):
        self.ensure_one()
        order = self.purchase_order_id
        discount_product = self._get_discount_product()

        product_lines = order.order_line.filtered(
            lambda l: not l.display_type
            and l.product_id != discount_product
            and l.product_qty
            and l.price_unit
        )
        if not product_lines:
            return self.env["purchase.order.line"]

        if self.discount_type == "amount":
            eligible_total = sum(product_lines.mapped("price_total"))
            fixed_taxes_amount = 0.0
            for line in product_lines:
                taxes = line.taxes_id.flatten_taxes_hierarchy()
                for tax in taxes.filtered(lambda t: t.amount_type == "fixed"):
                    fixed_taxes_amount += tax.amount * line.product_qty
            base_total = eligible_total - fixed_taxes_amount
            if not base_total:
                return self.env["purchase.order.line"]
            discount_percentage = self.discount_amount / base_total
        else:
            discount_percentage = self.discount_percentage

        if not discount_percentage:
            return self.env["purchase.order.line"]

        total_price_per_tax_groups = defaultdict(float)
        for line in product_lines:
            taxes = line.taxes_id.flatten_taxes_hierarchy()
            fixed_taxes = taxes.filtered(lambda t: t.amount_type == "fixed")
            taxes -= fixed_taxes
            total_price_per_tax_groups[taxes] += (
                line.price_unit * (1.0 - (line.discount or 0.0) / 100.0) * line.product_qty
            )

        discount_dp = self.env["decimal.precision"].precision_get("Discount")
        if len(total_price_per_tax_groups) == 1:
            taxes = next(iter(total_price_per_tax_groups.keys()))
            subtotal = total_price_per_tax_groups[taxes]
            vals_list = [
                self._prepare_discount_line_values(
                    product=discount_product,
                    amount=subtotal * discount_percentage,
                    taxes=taxes,
                    description=_(
                        "Discount %(percent)s%%",
                        percent=float_repr(discount_percentage * 100.0, discount_dp),
                    ),
                )
            ]
        else:
            vals_list = []
            for taxes, subtotal in total_price_per_tax_groups.items():
                desc = (
                    _(
                        "Discount %(percent)s%% - On products with taxes: %(taxes)s",
                        percent=float_repr(discount_percentage * 100.0, discount_dp),
                        taxes=", ".join(taxes.mapped("name")) or _("None"),
                    )
                    if self.discount_type != "amount"
                    else _(
                        "Discount - On products with taxes: %(taxes)s",
                        taxes=", ".join(taxes.mapped("name")) or _("None"),
                    )
                )
                vals_list.append(
                    self._prepare_discount_line_values(
                        product=discount_product,
                        amount=subtotal * discount_percentage,
                        taxes=taxes,
                        description=desc,
                    )
                )
        return self.env["purchase.order.line"].create(vals_list)

    def action_apply_discount(self):
        self.ensure_one()
        self = self.with_company(self.company_id)
        if self.discount_type == "pol_discount":
            discount_product = self.company_id.purchase_discount_product_id
            lines = self.purchase_order_id.order_line.filtered(
                lambda l: not l.display_type and (not discount_product or l.product_id != discount_product)
            )
            lines.write({"discount": self.discount_percentage * 100.0})
        else:
            self._create_discount_lines()
