from odoo import models
from odoo.tools import float_compare, float_is_zero


def _can_auto_validate_outgoing_picking(picking):
    """Return True if an outgoing picking can be auto-validated immediately."""
    if picking.picking_type_code != "outgoing" or picking.state in ("done", "cancel"):
        return False
    todo_moves = picking.move_ids.filtered(
        lambda m: m.state not in ("done", "cancel")
        and not float_is_zero(m.product_uom_qty, precision_rounding=m.product_uom.rounding)
    )
    if not todo_moves:
        return False
    for move in todo_moves:
        if move.product_id.tracking != "none":
            lot_qty = sum(
                move.move_line_ids.filtered(lambda ml: ml.lot_id or ml.lot_name).mapped("quantity")
            )
            if float_compare(lot_qty, move.product_uom_qty, precision_rounding=move.product_uom.rounding) < 0:
                return False
    return True


def _fill_unreserved_outgoing_quantities(picking, only_when_all_zero=False):
    """Fill move quantity to demand so zero/insufficient stock deducts into negative."""
    todo_moves = picking.move_ids.filtered(
        lambda m: m.state not in ("done", "cancel")
        and not float_is_zero(m.product_uom_qty, precision_rounding=m.product_uom.rounding)
    )
    if not todo_moves:
        return
    if only_when_all_zero and any(
        not float_is_zero(m.quantity, precision_rounding=m.product_uom.rounding)
        for m in todo_moves
    ):
        return

    for move in todo_moves:
        if move.product_id.tracking == "none":
            if float_compare(move.quantity, move.product_uom_qty, precision_rounding=move.product_uom.rounding) < 0:
                move.quantity = move.product_uom_qty
            if not move.picked:
                move.picked = True
        else:
            lot_qty = sum(
                move.move_line_ids.filtered(lambda ml: ml.lot_id or ml.lot_name).mapped("quantity")
            )
            if (
                not only_when_all_zero
                and not float_is_zero(lot_qty, precision_rounding=move.product_uom.rounding)
                and not move.picked
            ):
                move.picked = True


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_confirm(self):
        res = super().action_confirm()
        if self.env.context.get("skip_auto_validate_delivery"):
            return res
        for order in self:
            pickings = order.picking_ids.filtered(_can_auto_validate_outgoing_picking)
            for picking in pickings:
                picking_sudo = picking.with_company(order.company_id).sudo()
                _fill_unreserved_outgoing_quantities(picking_sudo, only_when_all_zero=False)
                picking_sudo.with_context(
                    skip_backorder=True,
                    skip_sms=True,
                    picking_ids_not_to_backorder=picking_sudo.ids,
                ).button_validate()
        return res


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def button_validate(self):
        for picking in self.filtered(
            lambda p: p.picking_type_code == "outgoing" and p.state not in ("done", "cancel")
        ):
            _fill_unreserved_outgoing_quantities(picking, only_when_all_zero=True)
        return super().button_validate()
