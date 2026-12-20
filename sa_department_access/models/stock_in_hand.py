from odoo import api, fields, models


def _resolve_stock_context(env, company, warehouse_id=False, picking_type_id=False, fiscal_position_id=False, location_id=False):
    """Return dict of location/warehouse context kwargs for reading qty_available."""
    company = company or env.company
    if location_id:
        loc = env["stock.location"].sudo().browse(location_id)
        if loc.exists() and loc.usage == "internal":
            return {"location": loc.id}

    wh = False
    if warehouse_id:
        wh = env["stock.warehouse"].sudo().browse(warehouse_id).exists()
    elif picking_type_id:
        wh = env["stock.picking.type"].sudo().browse(picking_type_id).warehouse_id
    elif fiscal_position_id:
        wh = env["stock.warehouse"].sudo().search(
            [("company_id", "=", company.id), ("department_fiscal_position_id", "=", fiscal_position_id)],
            limit=1,
        )

    if not wh:
        user = env.user.sudo()
        if user.restrict_department_access:
            wh = user.with_company(company).property_warehouse_id or (
                user.allowed_warehouse_ids.filtered(lambda w: w.company_id == company)[:1]
            )

    if wh:
        return {"warehouse_id": wh.id}
    return {}


def _format_name_search_with_stock(records, results):
    """Append '[Stock: qty]' to name_search tuples when show_stock_in_hand is enabled."""
    if not results or not records.env.context.get("show_stock_in_hand"):
        return results

    ctx = records.env.context
    comp_id = ctx.get("stock_company_id") or ctx.get("company_id")
    company = records.env["res.company"].sudo().browse(comp_id) if comp_id else records.env.company
    if not company.exists():
        company = records.env.company

    stock_ctx = _resolve_stock_context(
        records.env,
        company,
        warehouse_id=ctx.get("stock_warehouse_id"),
        picking_type_id=ctx.get("stock_picking_type_id"),
        fiscal_position_id=ctx.get("stock_fiscal_position_id"),
        location_id=ctx.get("stock_location_id"),
    )

    ids = [r[0] for r in results]
    prods = records.sudo().browse(ids).with_company(company).with_context(**stock_ctx)
    prod_map = {p.id: p for p in prods}

    use_free_qty = bool(ctx.get("stock_use_free_qty"))
    tag_label = "Free" if use_free_qty else "Stock"
    formatted = []
    for rec_id, label in results:
        p = prod_map.get(rec_id)
        if p and p.is_storable:
            if use_free_qty:
                if p._name == "product.template":
                    qty = sum(
                        p.product_variant_ids.sudo()
                        .with_company(company)
                        .with_context(**stock_ctx)
                        .mapped("free_qty")
                    )
                else:
                    qty = p.free_qty
            else:
                qty = p.qty_available
            uom_name = p.uom_id.name or ""
            qty_str = f"{qty:g}"
            suffix = f" [{tag_label}: {qty_str} {uom_name}]" if uom_name else f" [{tag_label}: {qty_str}]"
            formatted.append((rec_id, f"{label}{suffix}"))
        else:
            formatted.append((rec_id, label))
    return formatted


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        results = super().name_search(name=name, args=args, operator=operator, limit=limit)
        return _format_name_search_with_stock(self, results)


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        results = super().name_search(name=name, args=args, operator=operator, limit=limit)
        return _format_name_search_with_stock(self, results)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    stock_in_hand = fields.Float(
        string="On Hand",
        compute="_compute_stock_in_hand",
        digits="Product Unit of Measure",
    )

    @api.depends(
        "product_id",
        "move_id.state",
        "move_id.move_type",
        "move_id.company_id",
        "move_id.fiscal_position_id",
        "move_id.invoice_user_id",
        "move_id.invoice_line_ids.product_id",
        "move_id.invoice_line_ids.quantity",
        "move_id.invoice_line_ids.product_uom_id",
        "display_type",
    )
    def _compute_stock_in_hand(self):
        for line in self:
            if (
                not line.product_id
                or not line.product_id.is_storable
                or line.display_type in ("line_section", "line_note", "payment_term", "cogs")
            ):
                line.stock_in_hand = 0.0
                continue
            move = line.move_id
            company = move.company_id or self.env.company
            wh_id = False
            so_whs = line.sale_line_ids.mapped("order_id.warehouse_id") if hasattr(line, "sale_line_ids") else False
            if so_whs:
                wh_id = so_whs[0].id
            elif getattr(line, "purchase_line_id", False) and line.purchase_line_id.order_id.picking_type_id.warehouse_id:
                wh_id = line.purchase_line_id.order_id.picking_type_id.warehouse_id.id
            stock_ctx = _resolve_stock_context(
                self.env,
                company,
                warehouse_id=wh_id,
                fiscal_position_id=move.fiscal_position_id.id if move.fiscal_position_id else False,
            )
            prod = line.product_id.sudo().with_company(company).with_context(**stock_ctx)
            if move.move_type == "out_invoice":
                free = prod.free_qty
                if move.state == "draft" and not line.sale_line_ids:
                    prior_qty = 0.0
                    base_uom = line.product_id.uom_id
                    for sibling in move.invoice_line_ids:
                        if sibling == line:
                            break
                        if (
                            sibling.display_type == "product"
                            and sibling.product_id == line.product_id
                            and not sibling.sale_line_ids
                        ):
                            uom = sibling.product_uom_id or base_uom
                            prior_qty += uom._compute_quantity(sibling.quantity, base_uom, raise_if_failure=False)
                    free = max(0.0, free - prior_qty)
                line.stock_in_hand = free
            else:
                line.stock_in_hand = prod.qty_available


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    stock_in_hand = fields.Float(
        string="On Hand",
        compute="_compute_stock_in_hand",
        digits="Product Unit of Measure",
    )

    @api.depends(
        "product_id",
        "line_location_id",
        "order_id.state",
        "order_id.company_id",
        "order_id.warehouse_id",
        "order_id.store_location_id",
        "order_id.order_line.product_id",
        "order_id.order_line.line_location_id",
        "order_id.order_line.product_uom_qty",
        "order_id.order_line.product_uom",
        "order_id.order_line.sequence",
        "display_type",
    )
    def _compute_stock_in_hand(self):
        for line in self:
            if not line.product_id or not line.product_id.is_storable or line.display_type in ("line_section", "line_note"):
                line.stock_in_hand = 0.0
                continue
            order = line.order_id
            company = order.company_id or self.env.company
            effective_loc = (
                line.line_location_id
                or order.store_location_id
                or (order.warehouse_id.lot_stock_id if order.warehouse_id else False)
            )
            stock_ctx = _resolve_stock_context(
                self.env,
                company,
                warehouse_id=order.warehouse_id.id if order.warehouse_id else False,
                location_id=effective_loc.id if effective_loc else False,
            )
            free = line.product_id.sudo().with_company(company).with_context(**stock_ctx).free_qty
            if order.state in ("draft", "sent"):
                prior_qty = 0.0
                base_uom = line.product_id.uom_id
                for sibling in order.order_line:
                    if sibling == line:
                        break
                    if not sibling.display_type and sibling.product_id == line.product_id:
                        sib_loc = (
                            sibling.line_location_id
                            or order.store_location_id
                            or (order.warehouse_id.lot_stock_id if order.warehouse_id else False)
                        )
                        if effective_loc and sib_loc and effective_loc != sib_loc:
                            if not (
                                effective_loc.parent_path
                                and sib_loc.parent_path
                                and sib_loc.parent_path.startswith(effective_loc.parent_path)
                            ):
                                continue
                        uom = sibling.product_uom or base_uom
                        prior_qty += uom._compute_quantity(sibling.product_uom_qty, base_uom, raise_if_failure=False)
                free = max(0.0, free - prior_qty)
            line.stock_in_hand = free


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    stock_in_hand = fields.Float(
        string="On Hand",
        compute="_compute_stock_in_hand",
        digits="Product Unit of Measure",
    )

    @api.depends("product_id", "order_id.company_id", "order_id.picking_type_id", "display_type")
    def _compute_stock_in_hand(self):
        for line in self:
            if not line.product_id or not line.product_id.is_storable or line.display_type in ("line_section", "line_note"):
                line.stock_in_hand = 0.0
                continue
            order = line.order_id
            company = order.company_id or self.env.company
            stock_ctx = _resolve_stock_context(
                self.env,
                company,
                picking_type_id=order.picking_type_id.id if order.picking_type_id else False,
            )
            line.stock_in_hand = line.product_id.sudo().with_company(company).with_context(**stock_ctx).qty_available


class StockMove(models.Model):
    _inherit = "stock.move"

    product_uom = fields.Many2one(string="Unit")
    stock_in_hand = fields.Float(
        string="On Hand",
        compute="_compute_stock_in_hand",
        digits="Product Unit of Measure",
    )

    @api.depends("product_id", "company_id", "location_id", "picking_id.picking_type_id")
    def _compute_stock_in_hand(self):
        for move in self:
            if not move.product_id or not move.product_id.is_storable:
                move.stock_in_hand = 0.0
                continue
            company = move.company_id or self.env.company
            stock_ctx = _resolve_stock_context(
                self.env,
                company,
                picking_type_id=move.picking_id.picking_type_id.id if move.picking_id.picking_type_id else False,
                location_id=move.location_id.id if move.location_id else False,
            )
            move.stock_in_hand = move.product_id.sudo().with_company(company).with_context(**stock_ctx).qty_available
