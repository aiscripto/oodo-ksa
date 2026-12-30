import re

from odoo import _, api, fields, models


def _assign_line_sr_no(lines, skip_fn=None):
    """Assign 1-based sequential line numbers in sequence order, leaving section/note lines blank."""
    ordered = lines.sorted(key=lambda l: (l.sequence or 0, l.id if isinstance(l.id, int) else 999999999))
    counter = 0
    for line in ordered:
        if skip_fn and skip_fn(line):
            line.sr_no = ""
        else:
            counter += 1
            line.sr_no = str(counter)
    return ordered


def _compute_sr_no_for_parent(records, parent_field, lines_field, skip_fn=None):
    """Compute sr_no across each parent's lines and always assign fallback values for every record in records."""
    assigned = records.env[records._name]
    for parent in records.mapped(parent_field):
        siblings = parent[lines_field] | records.filtered(lambda r: r[parent_field] == parent)
        assigned |= _assign_line_sr_no(siblings, skip_fn=skip_fn)
    for rec in (records - assigned):
        rec.sr_no = "" if (skip_fn and skip_fn(rec)) else "1"


def _join_unique_names(names):
    seen = set()
    ordered = []
    for name in names:
        clean = (name or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)
    return ", ".join(ordered)


def _parse_serial_tokens(raw_text):
    if not raw_text:
        return []
    return [tok.strip() for tok in re.split(r"[\n,;]+", raw_text) if tok.strip()]


class SaleOrderLineSerial(models.Model):
    _inherit = "sale.order.line"

    sr_no = fields.Char(string="Sr.#", compute="_compute_sr_no")
    product_tracking = fields.Selection(related="product_id.tracking", string="Tracking")
    lot_ids = fields.Many2many(
        "stock.lot",
        "sa_sale_line_stock_lot_rel",
        "sale_line_id",
        "lot_id",
        string="Serial / Lot",
        domain="[('product_id', '=', product_id)]",
        copy=False,
        help="Optional Lot or Serial Numbers to reserve on delivery for tracked products.",
    )
    serial_no_display = fields.Char(
        string="Serial / Lot No.",
        compute="_compute_serial_no_display",
    )

    @api.depends("order_id.order_line", "order_id.order_line.sequence", "display_type")
    def _compute_sr_no(self):
        _compute_sr_no_for_parent(
            self,
            "order_id",
            "order_line",
            skip_fn=lambda l: l.display_type in ("line_section", "line_note"),
        )

    @api.depends("lot_ids", "lot_ids.name", "move_ids.state", "move_ids.lot_ids", "move_ids.lot_ids.name")
    def _compute_serial_no_display(self):
        for line in self:
            move_lots = line.move_ids.filtered(lambda m: m.state != "cancel").mapped("lot_ids").mapped("name")
            chosen_lots = line.lot_ids.mapped("name")
            line.serial_no_display = _join_unique_names(move_lots or chosen_lots)


class PurchaseOrderLineSerial(models.Model):
    _inherit = "purchase.order.line"

    sr_no = fields.Char(string="Sr.#", compute="_compute_sr_no")
    product_tracking = fields.Selection(related="product_id.tracking", string="Tracking")
    lot_names = fields.Char(
        string="Enter S/N",
        copy=False,
        help="Optional comma-separated Serial or Lot numbers to pre-fill on the incoming receipt.",
    )
    serial_no_display = fields.Char(
        string="Serial / Lot No.",
        compute="_compute_serial_no_display",
    )

    @api.depends("order_id.order_line", "order_id.order_line.sequence", "display_type")
    def _compute_sr_no(self):
        _compute_sr_no_for_parent(
            self,
            "order_id",
            "order_line",
            skip_fn=lambda l: l.display_type in ("line_section", "line_note"),
        )

    @api.depends("lot_names", "move_ids.state", "move_ids.lot_ids", "move_ids.lot_ids.name", "move_ids.move_line_ids.lot_name")
    def _compute_serial_no_display(self):
        for line in self:
            active_moves = line.move_ids.filtered(lambda m: m.state != "cancel")
            received = active_moves.mapped("lot_ids").mapped("name") + active_moves.mapped("move_line_ids").filtered("lot_name").mapped("lot_name")
            line.serial_no_display = _join_unique_names(received) or _join_unique_names(_parse_serial_tokens(line.lot_names))


class AccountMoveLineSerial(models.Model):
    _inherit = "account.move.line"

    sr_no = fields.Char(string="Sr.#", compute="_compute_sr_no")
    serial_no_display = fields.Char(
        string="Serial / Lot No.",
        compute="_compute_serial_no_display",
    )

    @api.depends("move_id.invoice_line_ids", "move_id.invoice_line_ids.sequence", "display_type")
    def _compute_sr_no(self):
        _compute_sr_no_for_parent(
            self,
            "move_id",
            "invoice_line_ids",
            skip_fn=lambda l: l.display_type != "product",
        )

    @api.depends(
        "sale_line_ids",
        "sale_line_ids.lot_ids",
        "sale_line_ids.move_ids.lot_ids",
        "purchase_line_id",
        "purchase_line_id.lot_names",
        "purchase_line_id.move_ids.lot_ids",
    )
    def _compute_serial_no_display(self):
        for line in self:
            names = []
            for sl in line.sale_line_ids:
                names.extend(_parse_serial_tokens(sl.serial_no_display))
            if line.purchase_line_id:
                names.extend(_parse_serial_tokens(line.purchase_line_id.serial_no_display))
            line.serial_no_display = _join_unique_names(names)


class StockMoveSerial(models.Model):
    _inherit = "stock.move"

    sr_no = fields.Char(string="Sr.#", compute="_compute_sr_no")
    serial_no_display = fields.Char(
        string="Serial / Lot No.",
        compute="_compute_serial_no_display",
    )

    @api.depends(
        "picking_id.move_ids_without_package",
        "picking_id.move_ids_without_package.sequence",
        "picking_id.move_ids",
        "picking_id.move_ids.sequence",
        "sequence",
    )
    def _compute_sr_no(self):
        _compute_sr_no_for_parent(self, "picking_id", "move_ids_without_package")

    @api.depends("lot_ids", "lot_ids.name", "move_line_ids.lot_id", "move_line_ids.lot_name")
    def _compute_serial_no_display(self):
        for move in self:
            names = move.lot_ids.mapped("name") + move.move_line_ids.filtered("lot_name").mapped("lot_name")
            move.serial_no_display = _join_unique_names(names)

    def _action_assign(self, force_qty=False):
        res = super()._action_assign(force_qty=force_qty)
        for move in self:
            if (
                move.sale_line_id
                and move.sale_line_id.lot_ids
                and move.product_id.tracking != "none"
                and move.state in ("confirmed", "partially_available", "assigned")
            ):
                chosen_lots = move.sale_line_id.lot_ids.filtered(lambda l: l.product_id == move.product_id)
                if not chosen_lots:
                    continue
                move.move_line_ids.unlink()
                remaining = move.product_uom_qty
                per_lot_qty = 1.0 if move.product_id.tracking == "serial" else remaining
                for lot in chosen_lots:
                    if remaining <= 0:
                        break
                    take = min(per_lot_qty, remaining)
                    self.env["stock.move.line"].create({
                        "move_id": move.id,
                        "picking_id": move.picking_id.id,
                        "product_id": move.product_id.id,
                        "product_uom_id": move.product_uom.id,
                        "location_id": move.location_id.id,
                        "location_dest_id": move.location_dest_id.id,
                        "lot_id": lot.id,
                        "quantity": take,
                        "company_id": move.company_id.id,
                    })
                    remaining -= take
        return res

    def _action_confirm(self, merge=True, merge_into=False):
        moves = super()._action_confirm(merge=merge, merge_into=merge_into)
        Lot = self.env["stock.lot"]
        for move in moves:
            if (
                move.purchase_line_id
                and move.purchase_line_id.lot_names
                and move.product_id.tracking != "none"
                and move.picking_id.picking_type_code == "incoming"
                and not move.move_line_ids.filtered(lambda ml: ml.lot_id or ml.lot_name)
            ):
                tokens = _parse_serial_tokens(move.purchase_line_id.lot_names)
                if not tokens:
                    continue
                move.move_line_ids.unlink()
                remaining = move.product_uom_qty or float(len(tokens))
                for idx, tok in enumerate(tokens):
                    if remaining <= 0:
                        break
                    lot = Lot.search([
                        ("name", "=", tok),
                        ("product_id", "=", move.product_id.id),
                        ("company_id", "=", move.company_id.id),
                    ], limit=1)
                    if not lot:
                        lot = Lot.create({
                            "name": tok,
                            "product_id": move.product_id.id,
                            "company_id": move.company_id.id,
                        })
                    if move.product_id.tracking == "serial":
                        qty = 1.0
                    else:
                        qty = remaining if idx == len(tokens) - 1 else min(remaining, remaining / max(1, len(tokens) - idx))
                    self.env["stock.move.line"].create({
                        "move_id": move.id,
                        "picking_id": move.picking_id.id,
                        "product_id": move.product_id.id,
                        "product_uom_id": move.product_uom.id,
                        "location_id": move.location_id.id,
                        "location_dest_id": move.location_dest_id.id,
                        "lot_id": lot.id,
                        "lot_name": lot.name,
                        "quantity": qty,
                        "company_id": move.company_id.id,
                    })
                    remaining -= qty
        return moves
