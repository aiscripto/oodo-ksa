/** @odoo-module **/

import { rpc } from "@web/core/network/rpc";
import { Record } from "@web/model/relational_model/record";
import { RelationalModel } from "@web/model/relational_model/relational_model";

class ProductCatalogListRecord extends Record {
    setup(config, data, options = {}) {
        this.productCatalogData = data.productCatalogData;
        data = { ...data };
        delete data.productCatalogData;
        super.setup(config, data, options);
    }
}

export class ProductCatalogListModel extends RelationalModel {
    static Record = ProductCatalogListRecord;

    async _loadData(params) {
        const result = await super._loadData(...arguments);
        if (!params.isMonoRecord && !params.groupBy.length) {
            const tableInfo = await rpc(
                "/product/catalog/table_lines_info",
                this._getOrderLinesInfoParams(params, result.records.map((rec) => rec.id))
            );
            for (const record of result.records) {
                record.productCatalogData = tableInfo[record.id];
            }
        }
        return result;
    }

    _getOrderLinesInfoParams(params, productIds) {
        return {
            order_id: params.context.order_id || params.context.product_catalog_order_id,
            product_ids: productIds,
            res_model: params.context.product_catalog_order_model,
            child_field: params.context?.child_field,
        };
    }
}
