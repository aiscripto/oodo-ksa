/** @odoo-module **/

import { onWillStart, useState, useSubEnv } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { useBus, useService } from "@web/core/utils/hooks";
import { ListController } from "@web/views/list/list_controller";
import { playScanSound } from "../barcode/barcode_scan_box";

export class ProductCatalogListController extends ListController {
    static template = "sa_department_access.ProductCatalogListController";

    setup() {
        super.setup();
        this.action = useService("action");
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.barcode = useService("barcode");
        this.orderId = this.props.context.order_id || this.props.context.product_catalog_order_id;
        this.orderResModel = this.props.context.product_catalog_order_model;

        this.batchState = useState({
            changes: {},
            applying: false,
            scanValue: "",
            backLabel: _t("Back"),
            applyVerb: _t("Add Selected Items"),
        });

        useBus(this.barcode.bus, "barcode_scanned", (ev) => {
            this._handleCatalogBarcode(ev.detail?.barcode);
        });

        useSubEnv({
            catalogBatch: {
                state: this.batchState,
                getRowState: this.getRowState.bind(this),
                toggleRow: this.toggleRow.bind(this),
                setRowQuantity: this.setRowQuantity.bind(this),
                setRowLocation: this.setRowLocation.bind(this),
                toggleAllVisible: this.toggleAllVisible.bind(this),
                areAllVisibleSelected: this.areAllVisibleSelected.bind(this),
            },
        });

        onWillStart(async () => this._loadOrderLabels());
    }

    async _loadOrderLabels() {
        if (!this.orderId || !this.orderResModel) {
            return;
        }
        const fields = this.orderResModel === "account.move" ? ["state", "move_type"] : ["state"];
        const info = await this.orm.searchRead(this.orderResModel, [["id", "=", this.orderId]], fields);
        const rec = info[0] || {};
        if (this.orderResModel === "account.move") {
            if (rec.move_type === "in_invoice" || rec.move_type === "in_refund") {
                this.batchState.backLabel = _t("Back to Bill");
                this.batchState.applyVerb = _t("Add to Bill");
            } else {
                this.batchState.backLabel = _t("Back to Invoice");
                this.batchState.applyVerb = _t("Add to Invoice");
            }
        } else if (this.orderResModel === "stock.picking") {
            this.batchState.backLabel = _t("Back to Transfer");
            this.batchState.applyVerb = _t("Add to Transfer");
        } else if (["draft", "sent"].includes(rec.state)) {
            if (this.orderResModel === "purchase.order") {
                this.batchState.backLabel = _t("Back to RFQ");
                this.batchState.applyVerb = _t("Add to RFQ");
            } else {
                this.batchState.backLabel = _t("Back to Quotation");
                this.batchState.applyVerb = _t("Add to Quotation");
            }
        } else {
            this.batchState.backLabel = _t("Back to Order");
            this.batchState.applyVerb = _t("Add to Order");
        }
    }

    getRowState(record) {
        const pid = record.resId;
        const data = record.productCatalogData || {};
        const staged = this.batchState.changes[pid];
        if (staged) {
            return staged;
        }
        const initQty = Number(data.quantity || 0);
        const initLocId = data.selectedLocationId || false;
        return {
            product_id: pid,
            checked: initQty > 0,
            quantity: initQty,
            location_id: initLocId,
            initialQty: initQty,
            initialLocId: initLocId,
        };
    }

    _ensureStaged(record) {
        const pid = record.resId;
        if (!this.batchState.changes[pid]) {
            this.batchState.changes[pid] = { ...this.getRowState(record) };
        }
        return this.batchState.changes[pid];
    }

    toggleRow(record, forceChecked = null) {
        const data = record.productCatalogData || {};
        if (data.readOnly) {
            return;
        }
        const entry = this._ensureStaged(record);
        const nextChecked = forceChecked !== null ? forceChecked : !entry.checked;
        entry.checked = nextChecked;
        if (nextChecked && (!entry.quantity || entry.quantity <= 0)) {
            entry.quantity = 1;
        } else if (!nextChecked) {
            entry.quantity = 0;
        }
    }

    setRowQuantity(record, rawValue) {
        const data = record.productCatalogData || {};
        if (data.readOnly) {
            return;
        }
        const parsed = parseFloat(rawValue);
        const qty = Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
        const entry = this._ensureStaged(record);
        entry.quantity = qty;
        entry.checked = qty > 0;
    }

    setRowLocation(record, rawLocId) {
        const data = record.productCatalogData || {};
        if (data.readOnly) {
            return;
        }
        const locId = rawLocId ? parseInt(rawLocId, 10) : false;
        const entry = this._ensureStaged(record);
        entry.location_id = locId;
    }

    areAllVisibleSelected() {
        const recs = (this.model.root.records || []).filter((r) => !(r.productCatalogData || {}).readOnly);
        return recs.length > 0 && recs.every((r) => this.getRowState(r).checked);
    }

    toggleAllVisible(checked) {
        const recs = (this.model.root.records || []).filter((r) => !(r.productCatalogData || {}).readOnly);
        for (const rec of recs) {
            this.toggleRow(rec, checked);
        }
    }

    get pendingItemsToApply() {
        const items = [];
        for (const entry of Object.values(this.batchState.changes)) {
            const qtyChanged = entry.quantity !== entry.initialQty;
            const locChanged = entry.quantity > 0 && entry.location_id !== entry.initialLocId;
            if (qtyChanged || locChanged) {
                items.push({
                    product_id: entry.product_id,
                    quantity: entry.quantity,
                    location_id: entry.location_id || false,
                });
            }
        }
        return items;
    }

    get selectedActiveCount() {
        const seen = new Set();
        let count = 0;
        for (const entry of Object.values(this.batchState.changes)) {
            seen.add(entry.product_id);
            if (entry.checked && entry.quantity > 0) {
                count++;
            }
        }
        for (const rec of this.model.root.records || []) {
            if (!seen.has(rec.resId) && this.getRowState(rec).checked) {
                count++;
            }
        }
        return count;
    }

    get applyButtonLabel() {
        const n = this.pendingItemsToApply.length;
        if (n > 0) {
            return `${this.batchState.applyVerb} (${n})`;
        }
        return this.batchState.applyVerb;
    }

    async onClickApplyBatch() {
        if (this.batchState.applying) {
            return;
        }
        const items = this.pendingItemsToApply;
        if (!items.length) {
            await this.backToOrder();
            return;
        }
        this.batchState.applying = true;
        try {
            await rpc("/product/catalog/batch_update_order_lines", {
                res_model: this.orderResModel,
                order_id: this.orderId,
                items,
                child_field: this.props.context?.child_field,
            });
            this.batchState.changes = {};
            await this.backToOrder();
        } catch (err) {
            this.batchState.applying = false;
            throw err;
        }
    }

    onCatalogScanInput(ev) {
        this.batchState.scanValue = ev.target.value;
    }

    async onCatalogScanKeyDown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.stopPropagation();
            const code = (this.batchState.scanValue || "").trim();
            if (code) {
                this.batchState.scanValue = "";
                await this._handleCatalogBarcode(code);
            }
        }
    }

    async _handleCatalogBarcode(rawCode) {
        const code = (rawCode || "").trim();
        if (!code || !this.orderId || !this.orderResModel) {
            return;
        }
        const localRec = (this.model.root.records || []).find((r) => {
            const d = r.productCatalogData || {};
            return d.barcode === code || d.defaultCode === code;
        });
        if (localRec) {
            const data = localRec.productCatalogData || {};
            if (data.readOnly) {
                playScanSound(true);
                return;
            }
            const cur = this.getRowState(localRec);
            this.setRowQuantity(localRec, Number(cur.quantity || 0) + 1);
            playScanSound(false);
            this.notification.add(
                _t("Scanned %s (Qty: %s)", data.displayName || code, this.batchState.changes[localRec.resId].quantity),
                { type: "success" }
            );
            return;
        }
        const res = await rpc("/product/catalog/find_by_barcode", {
            res_model: this.orderResModel,
            order_id: this.orderId,
            barcode: code,
            child_field: this.props.context?.child_field,
        });
        if (!res?.found || res.data?.readOnly) {
            playScanSound(true);
            this.notification.add(_t('No matching product found for "%s".', code), { type: "danger" });
            return;
        }
        const pid = res.product_id;
        const data = res.data || {};
        if (!this.batchState.changes[pid]) {
            const initQty = Number(data.quantity || 0);
            this.batchState.changes[pid] = {
                product_id: pid,
                checked: initQty > 0,
                quantity: initQty,
                location_id: data.selectedLocationId || false,
                initialQty: initQty,
                initialLocId: data.selectedLocationId || false,
            };
        }
        const entry = this.batchState.changes[pid];
        entry.quantity = Number(entry.quantity || 0) + 1;
        entry.checked = true;
        playScanSound(false);
        this.notification.add(
            _t("Scanned %s (Qty: %s)", data.displayName || code, entry.quantity),
            { type: "success" }
        );
    }

    async backToOrder() {
        if (this.env.config.breadcrumbs.length > 1) {
            await this.action.restore();
        } else {
            await this.action.doAction({
                type: "ir.actions.act_window",
                res_model: this.orderResModel,
                views: [[false, "form"]],
                view_mode: "form",
                res_id: this.orderId,
            });
        }
    }
}
