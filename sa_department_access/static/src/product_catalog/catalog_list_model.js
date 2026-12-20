/** @odoo-module **/

import { ProductCatalogKanbanModel } from "@product/product_catalog/kanban_model";

export class ProductCatalogListModel extends ProductCatalogKanbanModel {
    _getOrderLinesInfoParams(params, productIds) {
        return {
            order_id: params.context.order_id || params.context.product_catalog_order_id,
            product_ids: productIds,
            res_model: params.context.product_catalog_order_model,
            child_field: params.context?.child_field,
        };
    }
}
