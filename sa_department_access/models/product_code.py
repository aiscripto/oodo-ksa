from odoo import api, models


def _is_code_used(env, code, check_barcode=True):
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    tmpl_model = env["product.template"].sudo().with_context(active_test=False)
    if prod_model.search_count([("default_code", "=", code)], limit=1) or tmpl_model.search_count(
        [("default_code", "=", code)], limit=1
    ):
        return True
    if check_barcode and prod_model.search_count([("barcode", "=", code)], limit=1):
        return True
    return False


def _next_available_product_code(env):
    """Return the next unused product code from the sa.product.default.code sequence."""
    seq = env["ir.sequence"].sudo()
    for _attempt in range(100):
        code = seq.next_by_code("sa.product.default.code")
        if not code:
            return False
        if not _is_code_used(env, code, check_barcode=True):
            return code
    return seq.next_by_code("sa.product.default.code")


def _resolve_auto_barcode(env, preferred_code=False):
    """Return preferred_code if unused as a product barcode, else next sequence code."""
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    if preferred_code and not prod_model.search_count([("barcode", "=", preferred_code)], limit=1):
        return preferred_code
    return _next_available_product_code(env)


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("attribute_line_ids"):
                if not vals.get("default_code"):
                    code = _next_available_product_code(self.env)
                    if code:
                        vals["default_code"] = code
                if not vals.get("barcode"):
                    bc = _resolve_auto_barcode(self.env, vals.get("default_code"))
                    if bc:
                        vals["barcode"] = bc
        return super().create(vals_list)


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model_create_multi
    def create(self, vals_list):
        tmpl_model = self.env["product.template"].sudo()
        for vals in vals_list:
            if not vals.get("default_code"):
                tmpl_id = vals.get("product_tmpl_id")
                tmpl = tmpl_model.browse(tmpl_id) if tmpl_id else tmpl_model
                if not (tmpl.exists() and tmpl.default_code):
                    code = _next_available_product_code(self.env)
                    if code:
                        vals["default_code"] = code
            if not vals.get("barcode"):
                tmpl_id = vals.get("product_tmpl_id")
                tmpl = tmpl_model.browse(tmpl_id) if tmpl_id else tmpl_model
                # Skip overwriting single-variant template's own auto-barcode
                if not (tmpl.exists() and len(tmpl.product_variant_ids) <= 1 and tmpl.barcode):
                    bc = _resolve_auto_barcode(self.env, vals.get("default_code"))
                    if bc:
                        vals["barcode"] = bc
        return super().create(vals_list)
