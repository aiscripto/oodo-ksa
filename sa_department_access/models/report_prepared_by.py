from odoo import models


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


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_prepared_by_name(self):
        self.ensure_one()
        return _resolve_prepared_by_name(self, ("purchase_id", "sale_id", "user_id"))
