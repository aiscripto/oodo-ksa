from odoo.http import Controller, request, route


class SaProductCatalogController(Controller):
    @route("/product/catalog/batch_update_order_lines", auth="user", type="json")
    def product_catalog_batch_update_order_lines(self, res_model, order_id, items, **kwargs):
        """Apply multiple selected catalog items and quantities to the target order/invoice in one request."""
        order = request.env[res_model].browse(int(order_id))
        return order.with_company(order.company_id)._batch_update_catalog_lines(items, **kwargs)
