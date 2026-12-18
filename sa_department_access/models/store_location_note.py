from odoo import api, fields, models


def _format_sale_location_label(location):
    """Return user-facing store/bin name for a stock.location."""
    if not location:
        return ""
    if location.warehouse_id and location == location.warehouse_id.lot_stock_id:
        return location.complete_name or location.name or ""
    return location.name or location.complete_name or ""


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

    def _prepare_procurement_values(self, group_id=False):
        values = super()._prepare_procurement_values(group_id)
        if self.order_id.store_location_id:
            values["store_location_id"] = self.order_id.store_location_id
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
