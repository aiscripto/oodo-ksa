/** @odoo-module **/

import { ListArchParser } from "@web/views/list/list_arch_parser";
import { patch } from "@web/core/utils/patch";

patch(ListArchParser.prototype, {
    parse(xmlDoc, models, modelName) {
        const res = super.parse(...arguments);
        for (const col of res.columns || []) {
            if (col.type === "button_group" && !col.attrs?.width && col.buttons?.length) {
                const iconOnly = col.buttons.every((btn) => btn.icon && !btn.string);
                if (iconOnly) {
                    const uniqueNames = new Set(col.buttons.map((btn) => btn.name || btn.id)).size;
                    col.attrs = { ...(col.attrs || {}), width: `${Math.max(28, uniqueNames * 28)}px` };
                }
            }
        }
        return res;
    },
});
