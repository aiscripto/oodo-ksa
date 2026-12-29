/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { StaticList } from "@web/model/relational_model/static_list";

function computeSrNoMap(records, baseOffset = 0) {
    let counter = baseOffset;
    const result = [];
    for (const rec of records) {
        if (!rec?.data || !("sr_no" in rec.data)) {
            continue;
        }
        const dt = rec.data.display_type;
        const isProductRow = !dt || dt === "product";
        if (!isProductRow) {
            result.push([rec, ""]);
        } else {
            counter += 1;
            result.push([rec, String(counter)]);
        }
    }
    return result;
}

patch(StaticList.prototype, {
    _saComputeBaseOffset({ preferServer = false } = {}) {
        const pageOffset = this.offset || 0;
        if (pageOffset === 0) {
            this._saBaseOffset = 0;
            return 0;
        }

        const prevIds = (this._currentIds || []).slice(0, pageOffset);
        if (prevIds.length === pageOffset && this._cache && prevIds.every((id) => this._cache[id])) {
            let count = 0;
            for (const id of prevIds) {
                const cached = this._cache[id];
                const dt = cached.data?.display_type;
                if (!dt || dt === "product") {
                    count += 1;
                }
            }
            this._saBaseOffset = count;
            return count;
        }

        if (preferServer) {
            let skippedOnPage = 0;
            for (const rec of this.records || []) {
                if (!rec?.data || !("sr_no" in rec.data)) {
                    continue;
                }
                const dt = rec.data.display_type;
                if (!dt || dt === "product") {
                    const parsed = parseInt(rec.data.sr_no, 10);
                    if (Number.isInteger(parsed) && parsed > 0 && !rec.dirty) {
                        const base = Math.max(0, parsed - 1 - skippedOnPage);
                        this._saBaseOffset = base;
                        return base;
                    }
                    skippedOnPage += 1;
                }
            }
        }

        if (Number.isInteger(this._saBaseOffset)) {
            return this._saBaseOffset;
        }
        return pageOffset;
    },

    _saRefreshLineSrNo({ preferServer = false } = {}) {
        const baseOffset = this._saComputeBaseOffset({ preferServer });
        for (const [rec, val] of computeSrNoMap(this.records || [], baseOffset)) {
            if (rec.data.sr_no !== val) {
                rec.data.sr_no = val;
            }
        }
    },

    async _resequence(movedId, targetId) {
        const res = await super._resequence(...arguments);
        this._saRefreshLineSrNo();
        return res;
    },

    async _sort() {
        const res = await super._sort(...arguments);
        this._saRefreshLineSrNo();
        return res;
    },

    async _load() {
        const res = await super._load(...arguments);
        this._saRefreshLineSrNo({ preferServer: true });
        return res;
    },

    async delete(record) {
        const res = await super.delete(...arguments);
        this._saRefreshLineSrNo();
        return res;
    },

    async _addRecord() {
        const res = await super._addRecord(...arguments);
        this._saRefreshLineSrNo();
        return res;
    },
});
