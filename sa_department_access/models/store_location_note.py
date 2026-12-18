import re

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.tools import is_html_empty


STORE_NOTE_RE = re.compile(
    r"<p[^>]*>\s*(?:<strong[^>]*>)?\s*Store\s*/\s*Bin\s*:\s*(?:</strong>)?.*?</p>",
    re.IGNORECASE | re.DOTALL,
)


def _format_store_label(location):
    """Return user-facing store/bin name for a stock.location."""
    if not location:
        return ""
    if location.warehouse_id and location == location.warehouse_id.lot_stock_id:
        return location.complete_name or location.name or ""
    return location.name or location.complete_name or ""


def _has_store_note(html_text):
    return bool(html_text and STORE_NOTE_RE.search(str(html_text)))


def _upsert_store_note(existing_html, store_locations):
    """Insert, replace, or remove the Store / Bin line inside HTML narration."""
    labels = list(dict.fromkeys(_format_store_label(loc) for loc in (store_locations or ()) if loc))
    raw_body = "" if is_html_empty(existing_html) else str(existing_html)

    if not labels:
        if raw_body and STORE_NOTE_RE.search(raw_body):
            cleaned = STORE_NOTE_RE.sub("", raw_body).strip()
            return cleaned or False
        return existing_html

    note_p = str(Markup("<p><strong>Store / Bin:</strong> %s</p>") % escape(", ".join(labels)))
    if raw_body and STORE_NOTE_RE.search(raw_body):
        return STORE_NOTE_RE.sub(lambda _match: note_p, raw_body, count=1)
    if raw_body:
        return f"{raw_body}{note_p}"
    return note_p


def _extract_picking_store_locations(order):
    """Return distinct store/bin locations selected on outgoing deliveries or on the SO."""
    pickings = order.picking_ids.filtered(
        lambda p: p.state != "cancel" and p.picking_type_code == "outgoing"
    )
    picked_locs = order.env["stock.location"]
    for picking in pickings.sorted("id"):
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

    # Keep explicitly chosen sub-bins (not default WH/Stock), unless it matches order.store_location_id
    selected_bins = picked_locs.filtered(
        lambda l: not (l.warehouse_id and l == l.warehouse_id.lot_stock_id)
        or (order.store_location_id and l == order.store_location_id)
    )
    if selected_bins:
        return selected_bins
    if order.store_location_id:
        return order.store_location_id
    return order.env["stock.location"]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    store_location_id = fields.Many2one(
        "stock.location",
        string="Store / Bin",
        check_company=True,
        domain="[('usage', '=', 'internal'), '|', ('warehouse_id', '=', warehouse_id), ('warehouse_id', '=', False)]",
        help="Optional store/bin within the warehouse. Routes delivery from this store, shows its stock in hand, and adds the store name to Invoice Notes.",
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

    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        store_locs = _extract_picking_store_locations(self)
        if len(store_locs) == 1:
            invoice_vals["store_location_id"] = store_locs.id
        elif self.store_location_id:
            invoice_vals["store_location_id"] = self.store_location_id.id
        if store_locs:
            invoice_vals["narration"] = _upsert_store_note(invoice_vals.get("narration"), store_locs)
        return invoice_vals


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


class AccountMove(models.Model):
    _inherit = "account.move"

    store_location_id = fields.Many2one(
        "stock.location",
        string="Store / Bin",
        check_company=True,
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [company_id, False])]",
        help="Store/bin for this sale invoice. Shows stock in hand for that store and includes the store name in Notes.",
    )

    @api.onchange("store_location_id")
    def _onchange_store_location_id_note(self):
        for move in self:
            if move.is_sale_document():
                move.narration = _upsert_store_note(move.narration, move.store_location_id)

    @api.model_create_multi
    def create(self, vals_list):
        default_move_type = self.env.context.get("default_move_type")
        loc_model = self.env["stock.location"]
        for vals in vals_list:
            move_type = vals.get("move_type") or default_move_type
            if move_type in ("out_invoice", "out_refund") and vals.get("store_location_id"):
                if not _has_store_note(vals.get("narration")):
                    store_loc = loc_model.browse(vals["store_location_id"])
                    vals["narration"] = _upsert_store_note(vals.get("narration"), store_loc)
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if "store_location_id" in vals and not self.env.context.get("_skip_store_note_sync"):
            for move in self.filtered(lambda m: m.is_sale_document()):
                if vals.get("store_location_id") or _has_store_note(move.narration):
                    new_narration = _upsert_store_note(move.narration, move.store_location_id)
                    if new_narration != move.narration:
                        move.with_context(_skip_store_note_sync=True).write({"narration": new_narration})
        return res
