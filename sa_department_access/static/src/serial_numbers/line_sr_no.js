/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { StaticList } from "@web/model/relational_model/static_list";

function computeSrNoMap(records) {
    let counter = 0;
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
    _saRefreshLineSrNo() {
        for (const [rec, val] of computeSrNoMap(this.records || [])) {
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
        this._saRefreshLineSrNo();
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
