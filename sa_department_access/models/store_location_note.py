import re

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.tools import is_html_empty


PICK_FROM_NOTE_RE = re.compile(
    r"<p[^>]*>\s*(?:<strong[^>]*>)?\s*Pick\s+From\s*:\s*(?:</strong>)?.*?</p>",
    re.IGNORECASE | re.DOTALL,
)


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


def _build_pick_from_lines(picking):
    """Build per-product Pick From strings for an outgoing picking."""
    lines = []
    for move in picking.move_ids.sorted("id"):
        if move.state == "cancel" or not move.product_id:
            continue
        loc_qtys = {}
        move_lines = move.move_line_ids.sorted("id").filtered(
            lambda ml: ml.location_id.usage == "internal"
            and (ml.quantity > 0 or picking.state in ("assigned", "partially_available", "done"))
        )
        for ml in move_lines:
            qty = ml.product_uom_id._compute_quantity(ml.quantity, move.product_uom)
            loc_qtys[ml.location_id] = loc_qtys.get(ml.location_id, 0.0) + qty

        if not loc_qtys and move.location_id.usage == "internal":
            loc_qtys[move.location_id] = move.quantity or move.product_uom_qty

        if not loc_qtys:
            continue

        uom_name = (move.product_uom.name if move.product_uom else "") or ""
        loc_parts = []
        for loc, qty in loc_qtys.items():
            label = _format_sale_location_label(loc)
            if not label:
                continue
            if qty:
                qty_str = f"{qty:g} {uom_name}".strip()
                loc_parts.append(f"{label} ({qty_str})")
            else:
                loc_parts.append(label)
        if loc_parts:
            lines.append(f"{move.product_id.display_name}: {', '.join(loc_parts)}")
    return lines


def _upsert_pick_from_note(existing_html, pick_lines):
    """Insert or replace the Pick From paragraph in picking.note without touching manual notes."""
    raw_body = "" if is_html_empty(existing_html) else str(existing_html)
    if not pick_lines:
        if raw_body and PICK_FROM_NOTE_RE.search(raw_body):
            cleaned = PICK_FROM_NOTE_RE.sub("", raw_body).strip()
            return cleaned or False
        return existing_html

    joined = Markup("<br/>").join(escape(line) for line in pick_lines)
    note_p = str(Markup("<p><strong>Pick From:</strong><br/>%s</p>") % joined)
    if raw_body and PICK_FROM_NOTE_RE.search(raw_body):
        return PICK_FROM_NOTE_RE.sub(lambda _match: note_p, raw_body, count=1)
    if raw_body:
        return f"{raw_body}{note_p}"
    return note_p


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

    def _sync_pick_from_note(self):
        if self.env.context.get("_skip_pick_from_note_sync"):
            return
        for picking in self.filtered(lambda p: p.picking_type_code == "outgoing" and p.state != "cancel"):
            pick_lines = _build_pick_from_lines(picking)
            if not pick_lines:
                continue
            new_note = _upsert_pick_from_note(picking.note, pick_lines)
            if new_note != picking.note:
                picking.with_context(_skip_pick_from_note_sync=True).write({"note": new_note})

    @api.model_create_multi
    def create(self, vals_list):
        pickings = super().create(vals_list)
        pickings._sync_pick_from_note()
        return pickings

    def action_confirm(self):
        res = super().action_confirm()
        self._sync_pick_from_note()
        return res

    def action_assign(self):
        res = super().action_assign()
        self._sync_pick_from_note()
        return res

    def _action_done(self):
        res = super()._action_done()
        self._sync_pick_from_note()
        return res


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

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get("_skip_pick_from_note_sync"):
            lines.mapped("picking_id")._sync_pick_from_note()
        return lines

    def write(self, vals):
        old_pickings = self.mapped("picking_id")
        res = super().write(vals)
        if not self.env.context.get("_skip_pick_from_note_sync") and any(
            k in vals for k in ("location_id", "quantity", "picking_id", "state")
        ):
            (old_pickings | self.mapped("picking_id"))._sync_pick_from_note()
        return res

    def unlink(self):
        pickings = self.mapped("picking_id")
        res = super().unlink()
        if not self.env.context.get("_skip_pick_from_note_sync"):
            pickings._sync_pick_from_note()
        return res
