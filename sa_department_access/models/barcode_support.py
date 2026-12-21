import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .stock_in_hand import _resolve_stock_context
from .store_location_note import _format_sale_location_label


def _slug_location_barcode(location):
    """Build a short deterministic internal location barcode (e.g. LOC-STORE-1)."""
    base = (location.complete_name or location.name or "LOC").upper()
    if location.warehouse_id and location == location.warehouse_id.lot_stock_id:
        raw = location.warehouse_id.code or base
    else:
        raw = location.name or base
    slug = re.sub(r"[^A-Z0-9]+", "-", raw.upper()).strip("-") or "BIN"
    return f"LOC-{slug}"


def _find_barcode_product(env, scanned_code, company, domain_extra=()):
    """Resolve an exact product.product by barcode first, then fallback to default_code."""
    code = (scanned_code or "").strip()
    if not code:
        return env["product.product"]
    prod_model = env["product.product"].with_company(company)
    comp_domain = ["|", ("company_id", "=", False), ("company_id", "parent_of", company.id)]
    prod = prod_model.search([("barcode", "=", code), *comp_domain, *domain_extra], limit=1)
    if not prod:
        prod = prod_model.search([("default_code", "=", code), *comp_domain, *domain_extra], limit=1)
    return prod


def _find_barcode_location(env, scanned_code, company, warehouse=False):
    """Resolve an internal stock.location by exact barcode, complete_name, or name."""
    code = (scanned_code or "").strip()
    if not code:
        return env["stock.location"]
    domain = [("usage", "=", "internal"), ("company_id", "in", [False, company.id])]
    if warehouse and warehouse.lot_stock_id:
        domain.append(("id", "child_of", warehouse.lot_stock_id.id))
    loc_model = env["stock.location"]
    loc = loc_model.search([("barcode", "=", code), *domain], limit=1)
    if not loc:
        loc = loc_model.search(["|", ("complete_name", "=", code), ("name", "=", code), *domain], limit=1)
    return loc


class StockLocationBarcode(models.Model):
    _inherit = "stock.location"

    @api.model_create_multi
    def create(self, vals_list):
        locations = super().create(vals_list)
        for loc in locations:
            if loc.usage == "internal" and not loc.barcode:
                candidate = _slug_location_barcode(loc)
                if not self.sudo().search_count([("barcode", "=", candidate), ("id", "!=", loc.id)], limit=1):
                    loc.barcode = candidate
                else:
                    loc.barcode = f"{candidate}-{loc.id}"
        return locations


class SaleOrderBarcode(models.Model):
    _name = "sale.order"
    _inherit = ["sale.order", "barcodes.barcode_events_mixin"]

    last_scan_message = fields.Char(string="Last Scan", readonly=True, copy=False)
    scan_location_id = fields.Many2one("stock.location", string="Scan Location", copy=False, store=False)

    def on_barcode_scanned(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            return
        if self.state == "cancel" or (self.state == "sale" and self.locked):
            self.last_scan_message = f"ERR: Order {self.name} is locked/cancelled"
            return {"warning": {"title": _("Order Locked"), "message": _("Cannot add scanned items to a locked or cancelled order.")}}

        company = self.company_id or self.env.company
        loc = _find_barcode_location(self.env, code, company, warehouse=self.warehouse_id)
        if loc:
            self.scan_location_id = loc.id
            self.last_scan_message = f"Location: {_format_sale_location_label(loc)}"
            return

        prod = _find_barcode_product(self.env, code, company, [("sale_ok", "=", True)])
        if not prod:
            self.last_scan_message = f"ERR: Barcode not found ({code})"
            return {
                "warning": {
                    "title": _("Barcode Not Found"),
                    "message": _('No saleable product matched barcode or code "%s".', code),
                }
            }

        active_loc = (
            self.scan_location_id
            or (self.warehouse_id.lot_stock_id if self.warehouse_id else False)
        )
        existing = self.order_line.filtered(
            lambda l: not l.display_type
            and l.product_id == prod
            and (not active_loc or not l.line_location_id or l.line_location_id == active_loc)
        )[:1]

        if existing:
            existing.product_uom_qty = (existing.product_uom_qty or 0.0) + 1.0
            new_qty = existing.product_uom_qty
            target_line = existing
        else:
            line_vals = {
                "product_id": prod.id,
                "product_uom_qty": 1.0,
                "sequence": ((self.order_line and max(self.order_line.mapped("sequence")) + 1) or 10),
            }
            if active_loc:
                line_vals["line_location_id"] = active_loc.id
            target_line = self.env["sale.order.line"].new(line_vals)
            self.order_line += target_line
            new_qty = target_line.product_uom_qty

        loc_lbl = f" @ {_format_sale_location_label(active_loc)}" if active_loc else ""
        self.last_scan_message = f"{prod.display_name} -> Qty {new_qty:g}{loc_lbl}"

        if prod.is_storable:
            stock_ctx = _resolve_stock_context(
                self.env,
                company,
                warehouse_id=self.warehouse_id.id if self.warehouse_id else False,
                location_id=active_loc.id if active_loc else False,
            )
            free = prod.sudo().with_company(company).with_context(**stock_ctx).free_qty
            total_line_qty = sum(
                l.product_uom_qty
                for l in self.order_line
                if not l.display_type
                and l.product_id == prod
                and (not active_loc or l.line_location_id == active_loc)
            )
            if free <= 0 or total_line_qty > free:
                self.last_scan_message = f"WARN: {prod.display_name} Qty {total_line_qty:g} > On Hand {free:g}{loc_lbl}"
                return {
                    "warning": {
                        "title": _("Insufficient Stock"),
                        "message": _(
                            "%(prod)s has %(free).2f available%(loc)s (requested %(qty).2f).",
                            prod=prod.display_name,
                            free=free,
                            loc=loc_lbl,
                            qty=total_line_qty,
                        ),
                    }
                }


class AccountMoveBarcode(models.Model):
    _name = "account.move"
    _inherit = ["account.move", "barcodes.barcode_events_mixin"]

    last_scan_message = fields.Char(string="Last Scan", readonly=True, copy=False)

    def on_barcode_scanned(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            return
        if self.state != "draft" or self.move_type == "entry":
            self.last_scan_message = "ERR: Only draft invoices/bills support barcode scanning"
            return {"warning": {"title": _("Document Not Editable"), "message": _("Switch to a Draft invoice or bill to scan items.")}}

        company = self.company_id or self.env.company
        is_purchase = self.is_purchase_document(include_receipts=True)
        domain_extra = [("purchase_ok", "=", True)] if is_purchase else [("sale_ok", "=", True)]
        prod = _find_barcode_product(self.env, code, company, domain_extra)
        if not prod:
            self.last_scan_message = f"ERR: Barcode not found ({code})"
            return {
                "warning": {
                    "title": _("Barcode Not Found"),
                    "message": _('No matching product found for barcode or code "%s".', code),
                }
            }

        existing = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product" and l.product_id == prod
        )[:1]
        if existing:
            existing.quantity = (existing.quantity or 0.0) + 1.0
            new_qty = existing.quantity
        else:
            new_line = self.env["account.move.line"].new({
                "product_id": prod.id,
                "quantity": 1.0,
                "display_type": "product",
            })
            self.invoice_line_ids += new_line
            new_qty = new_line.quantity
        self.last_scan_message = f"{prod.display_name} -> Qty {new_qty:g}"


class PurchaseOrderBarcode(models.Model):
    _name = "purchase.order"
    _inherit = ["purchase.order", "barcodes.barcode_events_mixin"]

    last_scan_message = fields.Char(string="Last Scan", readonly=True, copy=False)

    def on_barcode_scanned(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            return
        if self.state in ("done", "cancel"):
            self.last_scan_message = f"ERR: PO {self.name} is locked/cancelled"
            return {"warning": {"title": _("Purchase Order Locked"), "message": _("Cannot scan items into a locked or cancelled Purchase Order.")}}

        company = self.company_id or self.env.company
        prod = _find_barcode_product(self.env, code, company, [("purchase_ok", "=", True)])
        if not prod:
            self.last_scan_message = f"ERR: Barcode not found ({code})"
            return {
                "warning": {
                    "title": _("Barcode Not Found"),
                    "message": _('No purchaseable product found for barcode or code "%s".', code),
                }
            }

        existing = self.order_line.filtered(
            lambda l: not l.display_type and l.product_id == prod
        )[:1]
        if existing:
            existing.product_qty = (existing.product_qty or 0.0) + 1.0
            new_qty = existing.product_qty
        else:
            new_line = self.env["purchase.order.line"].new({
                "product_id": prod.id,
                "product_uom": (prod.uom_po_id or prod.uom_id).id,
                "product_qty": 1.0,
                "sequence": ((self.order_line and max(self.order_line.mapped("sequence")) + 1) or 10),
            })
            self.order_line += new_line
            if hasattr(new_line, "onchange_product_id"):
                new_line.onchange_product_id()
            new_line.product_qty = 1.0
            new_qty = new_line.product_qty
        self.last_scan_message = f"{prod.display_name} -> Qty {new_qty:g}"


class StockPickingBarcode(models.Model):
    _name = "stock.picking"
    _inherit = ["stock.picking", "barcodes.barcode_events_mixin"]

    scan_location_id = fields.Many2one(
        "stock.location",
        string="Active Scan Bin",
        check_company=True,
        domain="[('usage', '=', 'internal')]",
    )
    last_scan_message = fields.Char(string="Last Scan", readonly=True, copy=False)

    def on_barcode_scanned(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            return
        if self.state in ("done", "cancel"):
            self.last_scan_message = f"ERR: Transfer {self.name} is done/cancelled"
            return {"warning": {"title": _("Transfer Completed"), "message": _("Cannot scan items on a completed or cancelled transfer.")}}

        company = self.company_id or self.env.company
        wh = self.picking_type_id.warehouse_id if self.picking_type_id else False
        loc = _find_barcode_location(self.env, code, company, warehouse=wh)
        if loc:
            self.scan_location_id = loc.id
            self.last_scan_message = f"Location: {_format_sale_location_label(loc)}"
            return

        prod = _find_barcode_product(self.env, code, company)
        if not prod:
            self.last_scan_message = f"ERR: Barcode not found ({code})"
            return {
                "warning": {
                    "title": _("Barcode Not Found"),
                    "message": _('No product or location found for barcode "%s".', code),
                }
            }

        matching_moves = self.move_ids_without_package.filtered(
            lambda m: m.state != "cancel" and m.product_id == prod
        )
        if self.scan_location_id:
            if self.picking_type_code == "incoming":
                loc_moves = matching_moves.filtered(lambda m: m.location_dest_id == self.scan_location_id)
            else:
                loc_moves = matching_moves.filtered(lambda m: m.location_id == self.scan_location_id)
            if loc_moves:
                matching_moves = loc_moves

        if self.state == "draft":
            if matching_moves:
                move = matching_moves[0]
                move.product_uom_qty = (move.product_uom_qty or 0.0) + 1.0
                new_qty = move.product_uom_qty
            else:
                src_loc = self.scan_location_id if (self.scan_location_id and self.picking_type_code != "incoming") else self.location_id
                dest_loc = self.scan_location_id if (self.scan_location_id and self.picking_type_code == "incoming") else self.location_dest_id
                new_move = self.env["stock.move"].new({
                    "name": prod.display_name or prod.name,
                    "product_id": prod.id,
                    "product_uom_qty": 1.0,
                    "product_uom": prod.uom_id.id,
                    "location_id": src_loc.id,
                    "location_dest_id": dest_loc.id,
                    "company_id": company.id,
                })
                self.move_ids_without_package += new_move
                new_qty = new_move.product_uom_qty
            self.last_scan_message = f"{prod.display_name} -> Demand {new_qty:g}"
            return

        if not matching_moves:
            self.last_scan_message = f"WARN: {prod.display_name} not in transfer"
            return {
                "warning": {
                    "title": _("Unexpected Product"),
                    "message": _("%s is not listed on this transfer.", prod.display_name),
                }
            }

        target = matching_moves.filtered(
            lambda m: not m.picked or (m.quantity or 0.0) < (m.product_uom_qty or 0.0)
        )[:1] or matching_moves[0]
        if not target.picked:
            target.quantity = 1.0
            target.picked = True
        else:
            target.quantity = (target.quantity or 0.0) + 1.0
        self.last_scan_message = f"{prod.display_name} -> Done {target.quantity:g} / {target.product_uom_qty:g}"
        if target.product_uom_qty and target.quantity > target.product_uom_qty:
            self.last_scan_message = f"WARN: {prod.display_name} Done {target.quantity:g} > Demand {target.product_uom_qty:g}"
            return {
                "warning": {
                    "title": _("Quantity Exceeds Demand"),
                    "message": _(
                        "Scanned %(done).2f of %(prod)s, exceeding demand %(demand).2f.",
                        done=target.quantity,
                        prod=prod.display_name,
                        demand=target.product_uom_qty,
                    ),
                }
            }


class SaBarcodeInventoryWizard(models.TransientModel):
    _name = "sa.barcode.inventory.wizard"
    _inherit = ["barcodes.barcode_events_mixin"]
    _description = "Barcode Stock Cycle Count Wizard"

    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    location_id = fields.Many2one(
        "stock.location",
        string="Count Location",
        required=True,
        domain="[('usage', '=', 'internal'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        default=lambda self: self._default_location_id(),
    )
    last_scan_message = fields.Char(string="Last Scan", readonly=True)
    line_ids = fields.One2many("sa.barcode.inventory.wizard.line", "wizard_id", string="Counted Items")

    def _default_location_id(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        return wh.lot_stock_id if wh else False

    def on_barcode_scanned(self, barcode):
        self.ensure_one()
        code = (barcode or "").strip()
        if not code:
            return
        company = self.company_id or self.env.company
        loc = _find_barcode_location(self.env, code, company)
        if loc:
            self.location_id = loc.id
            self.last_scan_message = f"Location: {_format_sale_location_label(loc)}"
            return

        prod = _find_barcode_product(self.env, code, company, [("is_storable", "=", True)])
        if not prod:
            self.last_scan_message = f"ERR: Barcode not found ({code})"
            return {
                "warning": {
                    "title": _("Barcode Not Found"),
                    "message": _('No storable product or location found for "%s".', code),
                }
            }

        existing = self.line_ids.filtered(lambda l: l.product_id == prod)[:1]
        if existing:
            existing.counted_qty = (existing.counted_qty or 0.0) + 1.0
            counted = existing.counted_qty
        else:
            sys_qty = prod.sudo().with_company(company).with_context(location=self.location_id.id).qty_available
            new_line = self.env["sa.barcode.inventory.wizard.line"].new({
                "product_id": prod.id,
                "system_qty": sys_qty,
                "counted_qty": 1.0,
            })
            self.line_ids += new_line
            counted = new_line.counted_qty
        self.last_scan_message = f"{prod.display_name} -> Counted {counted:g}"

    def action_apply_count(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Scan at least one product before applying the inventory count."))
        quant_model = self.env["stock.quant"].with_context(inventory_mode=True)
        for line in self.line_ids:
            quant = quant_model.search([
                ("product_id", "=", line.product_id.id),
                ("location_id", "=", self.location_id.id),
                ("company_id", "=", self.company_id.id),
            ], limit=1)
            if quant:
                quant.inventory_quantity = line.counted_qty
            else:
                quant = quant_model.create({
                    "product_id": line.product_id.id,
                    "location_id": self.location_id.id,
                    "inventory_quantity": line.counted_qty,
                })
            quant.action_apply_inventory()
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "title": _("Inventory Updated"),
            "message": _("Applied cycle count for %s product(s) in %s.", len(self.line_ids), _format_sale_location_label(self.location_id)),
            "type": "success",
            "sticky": False,
            "next": {"type": "ir.actions.act_window_close"},
        }}


class SaBarcodeInventoryWizardLine(models.TransientModel):
    _name = "sa.barcode.inventory.wizard.line"
    _description = "Barcode Stock Cycle Count Line"

    wizard_id = fields.Many2one("sa.barcode.inventory.wizard", ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Product", required=True)
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    system_qty = fields.Float(string="System Qty", digits="Product Unit of Measure", readonly=True)
    counted_qty = fields.Float(string="Counted Qty", digits="Product Unit of Measure")
    difference = fields.Float(string="Difference", compute="_compute_difference", digits="Product Unit of Measure")

    @api.depends("system_qty", "counted_qty")
    def _compute_difference(self):
        for line in self:
            line.difference = (line.counted_qty or 0.0) - (line.system_qty or 0.0)
