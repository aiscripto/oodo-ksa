/** @odoo-module **/

import { onMounted } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Field } from "@web/views/fields/field";
import { Many2OneField } from "@web/views/fields/many2one/many2one_field";

patch(Field.prototype, {
    get classNames() {
        const names = super.classNames;
        if (this.props.fieldInfo?.options?.no_clear) {
            names.o_field_no_clear = true;
        }
        return names;
    },
});

patch(Many2OneField.prototype, {
    setup() {
        super.setup(...arguments);
        const isNoClear = () =>
            Boolean(
                this.autocompleteContainerRef.el?.closest(".o_field_no_clear") ||
                this.__owl__?.parent?.component?.props?.fieldInfo?.options?.no_clear
            );
        const origUpdate = this.update;
        this.update = (value, params = {}) => {
            if (isNoClear() && !value && this.value) {
                this.state.isFloating = false;
                return Promise.resolve();
            }
            return origUpdate(value, params);
        };

        onMounted(() => {
            if (!isNoClear() || !this.autocompleteContainerRef.el) {
                return;
            }
            this.autocompleteContainerRef.el.addEventListener("focusout", () => {
                setTimeout(() => {
                    if (!isNoClear() || !this.value) {
                        return;
                    }
                    const input = this.autocompleteContainerRef.el?.querySelector("input");
                    if (input && !input.value.trim()) {
                        input.value = this.displayName || "";
                    }
                }, 150);
            });
        });
    },
});
