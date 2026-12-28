from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_repr


def _validate_discount_inputs(wizard, line_type, global_type):
    if wizard.discount_type in (line_type, global_type) and not (0.0 <= wizard.discount_percentage <= 1.0):
        raise ValidationError(_("Discount percentage must be between 0% and 100%."))
    if wizard.discount_type == "amount" and wizard.discount_amount < 0.0:
        raise ValidationError(_("Discount amount cannot be negative."))


def _get_or_create_discount_product(env, company, kind="purchase"):
    """Return (or create) the company service product used for global discount lines."""
    field_name = "purchase_discount_product_id" if kind == "purchase" else "sale_discount_product_id"
    existing = company[field_name]
    if existing:
        return existing

    name = _("Purchase Discount") if kind == "purchase" else _("Discount")
    product_model = env["product.product"].sudo()
    domain = [
        ("name", "=", name),
        ("type", "=", "service"),
        ("company_id", "in", (company.id, False)),
    ]
    found = product_model.search(domain, limit=1)
    if not found:
        vals = {
            "name": name,
            "type": "service",
            "is_storable": False,
            "list_price": 0.0,
            "standard_price": 0.0,
            "company_id": company.id,
            "taxes_id": [Command.clear()],
            "supplier_taxes_id": [Command.clear()],
        }
        if kind == "purchase":
            vals.update({"purchase_method": "purchase", "sale_ok": False, "purchase_ok": True})
        else:
            vals.update({"invoice_policy": "order", "sale_ok": True, "purchase_ok": False})
        found = product_model.create(vals)
    company.sudo()[field_name] = found.id
    return found


def _compute_discount_line_specs(lines, discount_product, qty_attr, tax_attr, discount_type, discount_percentage, discount_amount, discount_dp):
    """Return list of (taxes, amount, description) tuples grouped by tax set."""
    eligible = lines.filtered(
        lambda l: l.display_type in (False, "product")
        and l.product_id != discount_product
        and getattr(l, qty_attr)
        and l.price_unit
    )
    if not eligible:
        return []

    if discount_type == "amount":
        eligible_total = sum(eligible.mapped("price_total"))
        fixed_taxes_amount = 0.0
        for line in eligible:
            taxes = getattr(line, tax_attr).flatten_taxes_hierarchy()
            for tax in taxes.filtered(lambda t: t.amount_type == "fixed"):
                fixed_taxes_amount += tax.amount * getattr(line, qty_attr)
        base_total = eligible_total - fixed_taxes_amount
        if not base_total:
            return []
        pct = discount_amount / base_total
    else:
        pct = discount_percentage

    if not pct:
        return []

    total_per_tax = defaultdict(float)
    for line in eligible:
        taxes = getattr(line, tax_attr).flatten_taxes_hierarchy()
        taxes -= taxes.filtered(lambda t: t.amount_type == "fixed")
        total_per_tax[taxes] += line.price_unit * (1.0 - (line.discount or 0.0) / 100.0) * getattr(line, qty_attr)

    specs = []
    if len(total_per_tax) == 1:
        taxes, subtotal = next(iter(total_per_tax.items()))
        desc = _("Discount %(percent)s%%", percent=float_repr(pct * 100.0, discount_dp))
        specs.append((taxes, subtotal * pct, desc))
    else:
        for taxes, subtotal in total_per_tax.items():
            tax_names = ", ".join(taxes.mapped("name")) or _("None")
            desc = (
                _(
                    "Discount %(percent)s%% - On products with taxes: %(taxes)s",
                    percent=float_repr(pct * 100.0, discount_dp),
                    taxes=tax_names,
                )
                if discount_type != "amount"
                else _("Discount - On products with taxes: %(taxes)s", taxes=tax_names)
            )
            specs.append((taxes, subtotal * pct, desc))
    return specs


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
            _validate_discount_inputs(wizard, "pol_discount", "po_discount")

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
        order.check_access("write")
        discount_product = _get_or_create_discount_product(self.env, self.company_id, kind="purchase")
        discount_dp = self.env["decimal.precision"].precision_get("Discount")
        specs = _compute_discount_line_specs(
            order.order_line,
            discount_product,
            qty_attr="product_qty",
            tax_attr="taxes_id",
            discount_type=self.discount_type,
            discount_percentage=self.discount_percentage,
            discount_amount=self.discount_amount,
            discount_dp=discount_dp,
        )
        if not specs:
            return self.env["purchase.order.line"]
        vals_list = [
            self._prepare_discount_line_values(discount_product, amount, taxes, desc)
            for taxes, amount, desc in specs
        ]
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


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_open_discount_wizard(self):
        self.ensure_one()
        return {
            "name": _("Discount"),
            "type": "ir.actions.act_window",
            "res_model": "sa.account.move.discount",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_move_id": self.id,
            },
        }


class AccountMoveDiscount(models.TransientModel):
    _name = "sa.account.move.discount"
    _description = "Invoice / Bill Discount Wizard"

    move_id = fields.Many2one(
        comodel_name="account.move",
        default=lambda self: self.env.context.get("active_id"),
        required=True,
    )
    company_id = fields.Many2one(related="move_id.company_id")
    currency_id = fields.Many2one(related="move_id.currency_id")
    discount_amount = fields.Monetary(string="Amount")
    discount_percentage = fields.Float(string="Percentage")
    discount_type = fields.Selection(
        selection=[
            ("am_discount", "Global Discount"),
            ("aml_discount", "On All Invoice Lines"),
            ("amount", "Fixed Amount"),
        ],
        default="am_discount",
        required=True,
    )

    @api.constrains("discount_type", "discount_percentage", "discount_amount")
    def _check_discount_amount(self):
        for wizard in self:
            _validate_discount_inputs(wizard, "aml_discount", "am_discount")

    def _get_discount_product(self):
        self.ensure_one()
        kind = "purchase" if self.move_id.is_purchase_document(include_receipts=True) else "sale"
        return _get_or_create_discount_product(self.env, self.company_id, kind=kind)

    def _create_discount_lines(self):
        self.ensure_one()
        move = self.move_id
        move.check_access("write")
        discount_product = self._get_discount_product()
        discount_dp = self.env["decimal.precision"].precision_get("Discount")
        specs = _compute_discount_line_specs(
            move.invoice_line_ids,
            discount_product,
            qty_attr="quantity",
            tax_attr="tax_ids",
            discount_type=self.discount_type,
            discount_percentage=self.discount_percentage,
            discount_amount=self.discount_amount,
            discount_dp=discount_dp,
        )
        if not specs:
            return
        commands = [
            Command.create({
                "product_id": discount_product.id,
                "name": desc,
                "quantity": 1.0,
                "product_uom_id": (discount_product.uom_po_id if move.is_purchase_document(include_receipts=True) else discount_product.uom_id).id or discount_product.uom_id.id,
                "sequence": 999,
                "price_unit": -amount,
                "discount": 0.0,
                "tax_ids": [Command.set(taxes.ids)],
            })
            for taxes, amount, desc in specs
        ]
        move.write({"invoice_line_ids": commands})

    def action_apply_discount(self):
        self.ensure_one()
        self = self.with_company(self.company_id)
        move = self.move_id
        if self.discount_type == "aml_discount":
            disc_products = self.company_id.purchase_discount_product_id | self.company_id.sale_discount_product_id
            lines = move.invoice_line_ids.filtered(
                lambda l: l.display_type in (False, "product") and l.product_id not in disc_products
            )
            lines.write({"discount": self.discount_percentage * 100.0})
        else:
            self._create_discount_lines()
