from odoo import api, fields, models


def _format_sale_location_label(location):
    """Return user-facing store/bin name for a stock.location."""
    if not location:
        return ""
    if location.warehouse_id and location == location.warehouse_id.lot_stock_id:
        return location.complete_name or location.name or ""
    return location.name or location.complete_name or ""


def _format_loc_qty_pairs(loc_qty_map, uom):
    """Format {location: qty} into 'Store-1' or 'Store-2 (1 Units), Store-1 (2 Units)'."""
    if not loc_qty_map:
        return ""
    if len(loc_qty_map) == 1:
        loc = next(iter(loc_qty_map.keys()))
        return _format_sale_location_label(loc)
    uom_name = (uom.name if uom else "") or ""
    parts = []
    for loc, qty in loc_qty_map.items():
        label = _format_sale_location_label(loc)
        if not label:
            continue
        if qty:
            qty_str = f"{qty:g} {uom_name}".strip()
            parts.append(f"{label} ({qty_str})")
        else:
            parts.append(label)
    return ", ".join(parts)


def _extract_delivery_sale_locations(picking):
    """Return distinct internal source locations used for a delivery picking."""
    if picking.picking_type_code != "outgoing":
        return picking.env["stock.location"]

    picked_locs = picking.env["stock.location"]
    move_lines = picking.move_line_ids.sorted("id").filtered(
        lambda ml: ml.location_id.usage == "internal"
        and (ml.quantity > 0 or picking.state in ("assigned", "partially_available", "done"))
    )
    locs = move_lines.mapped("location_id")
    if not locs:
        locs = picking.move_ids.sorted("id").filtered(
            lambda m: m.state != "cancel" and m.location_id.usage == "internal"
        ).mapped("location_id")
    for loc in locs:
        if loc not in picked_locs:
            picked_locs |= loc

    sub_bins = picked_locs.filtered(
        lambda l: not (l.warehouse_id and l == l.warehouse_id.lot_stock_id)
    )
    if sub_bins:
        return sub_bins
    if picked_locs:
        return picked_locs
    if picking.sale_id and picking.sale_id.store_location_id:
        return picking.sale_id.store_location_id
    if picking.location_id and picking.location_id.usage == "internal":
        return picking.location_id
    return picking.env["stock.location"]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    store_location_id = fields.Many2one(
        "stock.location",
        string="Sale Location",
        check_company=True,
        domain="[('usage', '=', 'internal'), '|', ('warehouse_id', '=', warehouse_id), ('warehouse_id', '=', False)]",
        help="Optional store/bin location for this sale. Shows stock in hand for that location and sets it on the Delivery Order.",
    )

    @api.onchange("warehouse_id")
    def _onchange_warehouse_clear_mismatched_store(self):
        for order in self:
            if (
                order.store_location_id
                and order.warehouse_id
                and order.store_location_id.warehouse_id
                and order.store_location_id.warehouse_id != order.warehouse_id
            ):
                order.store_location_id = False


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    line_location_id = fields.Many2one(
        "stock.location",
        string="Location",
        compute="_compute_line_location_id",
        store=True,
        readonly=False,
        check_company=True,
        domain="[('usage', '=', 'internal'), '|', ('warehouse_id', '=', parent.warehouse_id), ('warehouse_id', '=', False)]",
        help="Source store/bin location for this line. Updates On Hand quantity and routes delivery from this location.",
    )

    @api.depends("order_id.store_location_id", "order_id.warehouse_id", "display_type")
    def _compute_line_location_id(self):
        for line in self:
            if line.display_type in ("line_section", "line_note"):
                line.line_location_id = False
                continue
            if line.order_id.store_location_id:
                line.line_location_id = line.order_id.store_location_id
            elif line.order_id.warehouse_id and (
                not line.line_location_id
                or line.line_location_id.warehouse_id != line.order_id.warehouse_id
            ):
                line.line_location_id = line.order_id.warehouse_id.lot_stock_id

    def _prepare_procurement_values(self, group_id=False):
        values = super()._prepare_procurement_values(group_id)
        target_loc = self.line_location_id or self.order_id.store_location_id
        if target_loc:
            values["store_location_id"] = target_loc
        return values


class StockRule(models.Model):
    _inherit = "stock.rule"

    def _get_stock_move_values(
        self, product_id, product_qty, product_uom, location_dest_id, name, origin, company_id, values
    ):
        move_values = super()._get_stock_move_values(
            product_id, product_qty, product_uom, location_dest_id, name, origin, company_id, values
        )
        store_loc = values.get("store_location_id")
        if store_loc and isinstance(store_loc, int):
            store_loc = self.env["stock.location"].browse(store_loc)
        if (
            store_loc
            and store_loc.exists()
            and store_loc.usage == "internal"
            and move_values.get("location_id")
        ):
            src_loc = self.env["stock.location"].browse(move_values["location_id"])
            if (
                src_loc.exists()
                and store_loc.parent_path
                and src_loc.parent_path
                and store_loc.parent_path.startswith(src_loc.parent_path)
            ):
                move_values["location_id"] = store_loc.id
        return move_values


class StockPicking(models.Model):
    _inherit = "stock.picking"

    sale_location_display = fields.Char(
        string="Sale Location",
        compute="_compute_sale_location_display",
    )

    @api.depends(
        "picking_type_code",
        "state",
        "location_id",
        "sale_id.store_location_id",
        "move_ids.location_id",
        "move_ids.state",
        "move_line_ids.location_id",
        "move_line_ids.quantity",
    )
    def _compute_sale_location_display(self):
        for picking in self:
            locs = _extract_delivery_sale_locations(picking)
            labels = list(dict.fromkeys(_format_sale_location_label(l) for l in locs if l))
            picking.sale_location_display = ", ".join(labels) if labels else False

    def _get_location_pick_label(self, location):
        if not location or location.usage != "internal":
            return ""
        return _format_sale_location_label(location)

    def _get_move_pick_from_label(self, move):
        self.ensure_one()
        loc_qtys = {}
        move_lines = move.move_line_ids.sorted("id").filtered(
            lambda ml: ml.location_id.usage == "internal"
            and (ml.quantity > 0 or self.state in ("assigned", "partially_available", "done"))
        )
        for ml in move_lines:
            qty = ml.product_uom_id._compute_quantity(ml.quantity, move.product_uom)
            loc_qtys[ml.location_id] = loc_qtys.get(ml.location_id, 0.0) + qty
        if loc_qtys:
            return _format_loc_qty_pairs(loc_qtys, move.product_uom)
        if move.location_id.usage == "internal":
            return _format_sale_location_label(move.location_id)
        return ""


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    def _get_aggregated_product_quantities(self, **kwargs):
        aggregated_move_lines = super()._get_aggregated_product_quantities(**kwargs)
        loc_qtys_by_key = {}
        for move_line in self:
            if kwargs.get("except_package") and move_line.result_package_id:
                continue
            if move_line.location_id.usage != "internal":
                continue
            aggregated_properties = self._get_aggregated_properties(move_line=move_line)
            line_key = aggregated_properties["line_key"]
            uom = aggregated_properties["product_uom"]
            qty = move_line.product_uom_id._compute_quantity(move_line.quantity, uom)
            loc_map = loc_qtys_by_key.setdefault(line_key, {})
            loc_map[move_line.location_id] = loc_map.get(move_line.location_id, 0.0) + qty

        for line_key, line_vals in aggregated_move_lines.items():
            loc_map = loc_qtys_by_key.get(line_key)
            line_vals["pick_from"] = (
                _format_loc_qty_pairs(loc_map, line_vals["product_uom"]) if loc_map else ""
            )
        return aggregated_move_lines


class StockLocation(models.Model):
    _inherit = "stock.location"

    @api.depends("name", "complete_name", "usage", "warehouse_id", "warehouse_id.lot_stock_id")
    def _compute_display_name(self):
        super()._compute_display_name()
        for loc in self:
            if loc.usage == "internal":
                loc.display_name = _format_sale_location_label(loc)
