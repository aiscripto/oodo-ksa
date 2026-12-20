from odoo import api, models


def _next_available_product_code(env):
    """Return the next unused product code from the sa.product.default.code sequence."""
    seq = env["ir.sequence"].sudo()
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    tmpl_model = env["product.template"].sudo().with_context(active_test=False)
    for _attempt in range(100):
        code = seq.next_by_code("sa.product.default.code")
        if not code:
            return False
        if not prod_model.search_count([("default_code", "=", code)], limit=1) and not tmpl_model.search_count(
            [("default_code", "=", code)], limit=1
        ):
            return code
    return seq.next_by_code("sa.product.default.code")


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("default_code") and not vals.get("attribute_line_ids"):
                code = _next_available_product_code(self.env)
                if code:
                    vals["default_code"] = code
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
                if tmpl.exists() and tmpl.default_code:
                    # Single-variant template code will be copied by ProductTemplate.create
                    continue
                code = _next_available_product_code(self.env)
                if code:
                    vals["default_code"] = code
        return super().create(vals_list)
