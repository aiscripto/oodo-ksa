/** @odoo-module **/

import { onMounted } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Many2OneField, many2OneField } from "@web/views/fields/many2one/many2one_field";

patch(Many2OneField, {
    props: {
        ...Many2OneField.props,
        noClear: { type: Boolean, optional: true },
    },
    defaultProps: {
        ...Many2OneField.defaultProps,
        noClear: false,
    },
});

patch(many2OneField, {
    extractProps(fieldInfo, dynamicInfo) {
        const props = super.extractProps(fieldInfo, dynamicInfo);
        props.noClear = Boolean(fieldInfo.options && fieldInfo.options.no_clear);
        return props;
    },
});

patch(Many2OneField.prototype, {
    setup() {
        super.setup(...arguments);
        const origUpdate = this.update;
        this.update = (value, params = {}) => {
            if (this.props.noClear && !value && this.value) {
                this.state.isFloating = false;
                return Promise.resolve();
            }
            return origUpdate(value, params);
        };

        onMounted(() => {
            if (!this.props.noClear || !this.autocompleteContainerRef.el) {
                return;
            }
            this.autocompleteContainerRef.el.addEventListener("focusout", () => {
                setTimeout(() => {
                    if (!this.props.noClear || !this.value) {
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
