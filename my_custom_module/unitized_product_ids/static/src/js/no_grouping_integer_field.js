/** @odoo-module **/

import { registry } from "@web/core/registry";

const integerField = registry.category("fields").get("integer");

/**
 * Same integer field behavior, but overrides displayed formatting
 * to show the raw integer without locale grouping separators.
 */
class NoGroupingIntegerField extends integerField.component {
    get formattedValue() {
        const v = this.props.value;
        if (v === false || v === null || v === undefined) {
            return "";
        }
        // Raw rendering: no thousand separators
        return String(v);
    }
}

registry.category("fields").add("no_grouping_integer", {
    ...integerField,
    component: NoGroupingIntegerField,
    supportedTypes: ["integer"],
});
