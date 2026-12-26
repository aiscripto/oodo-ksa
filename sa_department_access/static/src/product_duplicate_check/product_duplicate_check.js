/** @odoo-module **/

import { Component, onMounted, onWillUnmount, useEffect, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

export class SaProductDuplicateCheck extends Component {
    static template = "sa_department_access.SaProductDuplicateCheck";
    static props = {
        ...standardWidgetProps,
    };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = useState({
            query: "",
            code: "",
            barcode: "",
            loading: false,
            searched: false,
            collapsed: false,
            matches: [],
        });

        this._debounceTimer = null;
        this._requestSeq = 0;
        this._sheetEl = null;

        const scheduleFromDom = () => {
            const nameInput = this._findInput("name");
            const codeInput = this._findInput("default_code");
            const barcodeInput = this._findInput("barcode");
            const q = nameInput ? nameInput.value : (this.props.record.data.name || "");
            const code = codeInput ? codeInput.value : (this.props.record.data.default_code || "");
            const bc = barcodeInput ? barcodeInput.value : (this.props.record.data.barcode || "");
            this._scheduleSearch(q, code, bc);
        };

        this._onDomInput = (ev) => {
            const fieldWrap = ev.target?.closest?.("[name='name'], [name='default_code'], [name='barcode']");
            if (fieldWrap) {
                scheduleFromDom();
            }
        };

        onMounted(() => {
            this._sheetEl = document.querySelector(".o_form_sheet") || document;
            this._sheetEl.addEventListener("input", this._onDomInput, true);
            this._scheduleSearch(
                this.props.record.data.name || "",
                this.props.record.data.default_code || "",
                this.props.record.data.barcode || "",
                0
            );
        });

        onWillUnmount(() => {
            if (this._debounceTimer) {
                clearTimeout(this._debounceTimer);
            }
            if (this._sheetEl) {
                this._sheetEl.removeEventListener("input", this._onDomInput, true);
            }
        });

        useEffect(
            () => {
                this._scheduleSearch(
                    this.props.record.data.name || "",
                    this.props.record.data.default_code || "",
                    this.props.record.data.barcode || "",
                    150
                );
            },
            () => [
                this.props.record.resId,
                this.props.record.data.name,
                this.props.record.data.default_code,
                this.props.record.data.barcode,
            ]
        );
    }

    _findInput(fieldName) {
        const root = this._sheetEl || document;
        return root.querySelector(`[name='${fieldName}'] textarea, [name='${fieldName}'] input`);
    }

    get _excludeTemplateId() {
        const rec = this.props.record;
        if (!rec.resId) {
            return false;
        }
        if (rec.resModel === "product.product") {
            const tmpl = rec.data.product_tmpl_id;
            return Array.isArray(tmpl) ? tmpl[0] : (tmpl || false);
        }
        return rec.resId;
    }

    _scheduleSearch(rawName, rawCode, rawBarcode, delay = 180) {
        const q = (rawName || "").trim();
        const code = (rawCode || "").trim();
        const bc = (rawBarcode || "").trim();

        this.state.query = q;
        this.state.code = code;
        this.state.barcode = bc;

        if (this._debounceTimer) {
            clearTimeout(this._debounceTimer);
        }

        if (q.length < 2 && !code && !bc) {
            this._requestSeq++;
            this.state.loading = false;
            this.state.searched = false;
            this.state.matches = [];
            return;
        }

        this.state.loading = true;
        const seq = ++this._requestSeq;
        this._debounceTimer = setTimeout(async () => {
            try {
                const results = await this.orm.call(
                    "product.template",
                    "sa_search_similar_products",
                    [],
                    {
                        query: q,
                        exclude_tmpl_id: this._excludeTemplateId,
                        default_code: code,
                        barcode: bc,
                        limit: 8,
                    }
                );
                if (seq !== this._requestSeq) {
                    return;
                }
                const raw = results || [];
                const exactOrCode = raw.filter(
                    (m) => m.match_type === "exact" || m.match_type === "code"
                );
                // Show exact/code duplicates when present; otherwise show strong matches only
                this.state.matches = exactOrCode.length
                    ? exactOrCode
                    : raw.filter((m) => m.match_type === "high");
                this.state.searched = true;
                this.state.collapsed = false;
            } catch {
                if (seq === this._requestSeq) {
                    this.state.matches = [];
                    this.state.searched = false;
                }
            } finally {
                if (seq === this._requestSeq) {
                    this.state.loading = false;
                }
            }
        }, delay);
    }

    get hasHardDuplicate() {
        return this.state.matches.some(
            (m) => m.match_type === "exact" || m.match_type === "code"
        );
    }

    get statusMode() {
        if (this.state.loading && !this.state.searched) {
            return "loading";
        }
        if (!this.state.searched) {
            return "idle";
        }
        if (!this.state.matches.length) {
            return "new";
        }
        return this.hasHardDuplicate ? "danger" : "warning";
    }

    badgeLabel(matchType) {
        if (matchType === "exact") {
            return "Exact Name";
        }
        if (matchType === "code") {
            return "Code / Barcode";
        }
        if (matchType === "high") {
            return "Strong Match";
        }
        return "Similar";
    }

    toggleCollapse() {
        this.state.collapsed = !this.state.collapsed;
    }

    async openExistingProduct(item) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "product.template",
            res_id: item.id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("view_widgets").add("sa_product_duplicate_check", {
    component: SaProductDuplicateCheck,
});
