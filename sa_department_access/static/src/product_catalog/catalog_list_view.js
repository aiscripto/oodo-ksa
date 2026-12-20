/** @odoo-module **/

import { ProductCatalogSearchPanel } from "@product/product_catalog/search/search_panel";
import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ProductCatalogListController } from "./catalog_list_controller";
import { ProductCatalogListModel } from "./catalog_list_model";
import { ProductCatalogListRenderer } from "./catalog_list_renderer";

export const productCatalogListView = {
    ...listView,
    Controller: ProductCatalogListController,
    Model: ProductCatalogListModel,
    Renderer: ProductCatalogListRenderer,
    SearchPanel: ProductCatalogSearchPanel,
};

registry.category("views").add("product_list_catalog", productCatalogListView);
