from odoo import models

from .store_location_note import _format_sale_location_label


def _resolve_prepared_by_name(record, fallback_fields=()):
    """Return human user name who prepared the record, skipping OdooBot (uid=1) when possible."""
    rec = record.sudo()
    if rec.create_uid and rec.create_uid.id != 1:
        return rec.create_uid.name
    for fname in fallback_fields:
        val = getattr(rec, fname, False)
        if not val:
            continue
        if val._name == "res.users" and val.id != 1:
            return val.name
        if hasattr(val, "create_uid") and val.create_uid and val.create_uid.id != 1:
            return val.create_uid.name
    if rec.write_uid and rec.write_uid.id != 1:
        return rec.write_uid.name
    return rec.create_uid.name if rec.create_uid else ""


class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_prepared_by_name(self):
        self.ensure_one()
        return _resolve_prepared_by_name(self, ("invoice_user_id",))

    def _get_invoice_source_orders(self):
        """Return distinct linked Sale Orders (sales docs) or Purchase Orders (bills)."""
        self.ensure_one()
        if self.is_purchase_document(include_receipts=True):
            return self.invoice_line_ids.purchase_line_id.order_id
        return self.invoice_line_ids.sale_line_ids.order_id

    def _get_invoice_quotation_display(self):
        """Return comma-separated Quotation / PO numbers for the invoice header."""
        self.ensure_one()
        orders = self._get_invoice_source_orders()
        if orders:
            return ", ".join(dict.fromkeys(orders.mapped("name")))
        return self.invoice_origin or ""

    def _get_invoice_delivery_display(self):
        """Return linked Delivery Order / Receipt picking numbers for the invoice header."""
        self.ensure_one()
        orders = self._get_invoice_source_orders()
        if not orders:
            return ""
        expected_code = "incoming" if self.is_purchase_document(include_receipts=True) else "outgoing"
        pickings = orders.mapped("picking_ids").filtered(
            lambda p: p.state != "cancel" and p.picking_type_code == expected_code
        )
        done_pickings = pickings.filtered(lambda p: p.state == "done")
        target = done_pickings or pickings
        return ", ".join(dict.fromkeys(target.mapped("name")))

    def _get_invoice_customer_ref_display(self):
        """Return Customer Reference (or SO client_order_ref / PO partner_ref)."""
        self.ensure_one()
        if self.ref:
            return self.ref
        orders = self._get_invoice_source_orders()
        if not orders:
            return ""
        field_name = "partner_ref" if self.is_purchase_document(include_receipts=True) else "client_order_ref"
        vals = [getattr(o, field_name) for o in orders if getattr(o, field_name, False)]
        return ", ".join(dict.fromkeys(vals))

    def _get_invoice_line_location_display(self, line):
        """Return dynamic store/bin location label for an invoice or bill line."""
        self.ensure_one()
        if line.display_type in ("line_section", "line_note"):
            return ""
        if self.is_purchase_document(include_receipts=True):
            po_line = line.purchase_line_id
            if po_line:
                moves = po_line.move_ids.filtered(lambda m: m.state != "cancel")
                locs = moves.mapped("move_line_ids.location_dest_id") or moves.mapped("location_dest_id")
                labels = list(dict.fromkeys(_format_sale_location_label(loc) for loc in locs if loc and loc.usage == "internal"))
                if labels:
                    return ", ".join(labels)
            return ""
        so_lines = line.sale_line_ids
        if so_lines:
            moves = so_lines.mapped("move_ids").filtered(lambda m: m.state != "cancel")
            move_lines = moves.mapped("move_line_ids").filtered(
                lambda ml: ml.location_id.usage == "internal" and (ml.quantity > 0 or ml.state in ("assigned", "done"))
            )
            locs = move_lines.mapped("location_id")
            if not locs:
                locs = so_lines.mapped("line_location_id") or so_lines.mapped("order_id.store_location_id")
            labels = list(dict.fromkeys(_format_sale_location_label(loc) for loc in locs if loc))
            return ", ".join(labels)
        return ""

    def _get_partner_building_display(self, partner):
        """Format dynamic Building / Street / Postal Code text without static fallback."""
        self.ensure_one()
        if not partner:
            return ""
        parts = []
        for val in (partner.street, partner.street2, partner.zip):
            clean = (val or "").strip()
            if clean and clean not in parts:
                parts.append(clean)
        return ", ".join(parts)

    def _get_partner_additional_no(self, partner):
        """Return additional address identifier if present on partner."""
        self.ensure_one()
        if not partner:
            return ""
        return (getattr(partner, "additional_info", False) or "").strip()

    def _get_invoice_signature_subtitle(self):
        """Return dynamic branch/warehouse or prepared-by user name for footer signature."""
        self.ensure_one()
        orders = self._get_invoice_source_orders()
        if "warehouse_id" in orders._fields:
            warehouses = orders.mapped("warehouse_id")
        elif "picking_type_id" in orders._fields:
            warehouses = orders.mapped("picking_type_id.warehouse_id")
        else:
            warehouses = self.env["stock.warehouse"]
        wh_names = list(dict.fromkeys(wh.name for wh in warehouses if wh and wh.name))
        prep = self._get_prepared_by_name()
        if wh_names and prep:
            return f"{', '.join(wh_names)} - {prep}"
        if wh_names:
            return ", ".join(wh_names)
        return prep or ""


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_prepared_by_name(self):
        self.ensure_one()
        return _resolve_prepared_by_name(self, ("purchase_id", "sale_id", "user_id"))
