/** @odoo-module **/

import { Component } from "@odoo/owl";

export class ProductCatalogListRenderer extends Component {
    static template = "sa_department_access.ProductCatalogListRenderer";
    static props = {
        list: Object,
        activeActions: { type: Object, optional: true },
        archInfo: { type: Object, optional: true },
        allowSelectors: { type: Boolean, optional: true },
        editable: { type: [String, Boolean], optional: true },
        onOpenFormView: { type: Function, optional: true },
        hasOpenFormViewButton: { type: Boolean, optional: true },
        openRecord: { type: Function, optional: true },
        noContentHelp: { type: String, optional: true },
        onAdd: { type: Function, optional: true },
        optionalActiveFields: { type: Object, optional: true },
    };

    get batch() {
        return this.env.catalogBatch;
    }

    get records() {
        return this.props.list.records || [];
    }

    get isPurchaseMode() {
        const first = this.records.find((r) => r.productCatalogData);
        return Boolean(first?.productCatalogData?.isPurchase);
    }

    get showLocationSelect() {
        const first = this.records.find((r) => r.productCatalogData);
        return Boolean(first?.productCatalogData?.showLocationSelect);
    }

    getRowData(record) {
        return record.productCatalogData || {};
    }

    getRowInHand(record) {
        const data = this.getRowData(record);
        const state = this.batch.getRowState(record);
        if (data.showLocationSelect && state.location_id && Array.isArray(data.locationOptions)) {
            const match = data.locationOptions.find((opt) => opt.id === state.location_id);
            if (match) {
                return Number(match.qty || 0).toFixed(2);
            }
        }
        return Number(data.inHand || 0).toFixed(2);
    }

    getRowInHandNumber(record) {
        return parseFloat(this.getRowInHand(record)) || 0;
    }

    formatNumber(val) {
        return Number(val || 0).toFixed(2);
    }

    onRowClick(record, ev) {
        if (ev.target.closest("input, select, option, button, a, label")) {
            return;
        }
        this.batch.toggleRow(record);
    }

    onHeaderCheckboxChange(ev) {
        this.batch.toggleAllVisible(Boolean(ev.target.checked));
    }

    onRowCheckboxChange(record, ev) {
        this.batch.toggleRow(record, Boolean(ev.target.checked));
    }

    onQtyInput(record, ev) {
        this.batch.setRowQuantity(record, ev.target.value);
    }

    onQtyFocus(ev) {
        ev.target.select();
    }

    onLocationChange(record, ev) {
        this.batch.setRowLocation(record, ev.target.value);
    }
}
