from odoo.http import Controller, request, route


from ..models.barcode_support import _find_barcode_product


class SaProductCatalogController(Controller):
    @route("/product/catalog/find_by_barcode", auth="user", type="json")
    def product_catalog_find_by_barcode(self, res_model, order_id, barcode, **kwargs):
        """Resolve a scanned barcode or default_code into table catalog row metadata."""
        order = request.env[res_model].browse(int(order_id))
        company = order.company_id or request.env.company
        is_purchase = bool(
            res_model == "purchase.order"
            or (res_model == "account.move" and order.is_purchase_document(include_receipts=True))
        )
        domain_extra = [("purchase_ok", "=", True)] if is_purchase else [("sale_ok", "=", True)]
        if res_model == "stock.picking":
            domain_extra = [("is_storable", "=", True)]
        prod = _find_barcode_product(request.env, barcode, company, domain_extra)
        if not prod:
            return {"found": False, "barcode": barcode}
        info = order.with_company(company)._get_product_catalog_table_info([prod.id], **kwargs)
        return {"found": True, "product_id": prod.id, "data": info.get(prod.id, {})}

    @route("/product/catalog/table_lines_info", auth="user", type="json")
    def product_catalog_table_lines_info(self, res_model, order_id, product_ids, **kwargs):
        """Return extended catalog columns (In Hand, Location, Rates, LSR, Cost, LPR) for the Table view."""
        order = request.env[res_model].browse(int(order_id))
        return order.with_company(order.company_id)._get_product_catalog_table_info(product_ids, **kwargs)

    @route("/product/catalog/batch_update_order_lines", auth="user", type="json")
    def product_catalog_batch_update_order_lines(self, res_model, order_id, items, **kwargs):
        """Apply multiple selected catalog items and quantities to the target order/invoice in one request."""
        order = request.env[res_model].browse(int(order_id))
        return order.with_company(order.company_id)._batch_update_catalog_lines(items, **kwargs)
