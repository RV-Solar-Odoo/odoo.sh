/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { onMounted, onPatched, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { buildM2OFieldDescription } from "@web/views/fields/many2one/many2one_field";
import { PartnerAutoCompleteMany2one } from "@partner_autocomplete/js/partner_autocomplete_many2one";

// An empty wholesale list would otherwise hide the menu, and the tabs with it.
patch(AutoComplete.prototype, {
    setup() {
        super.setup();
        onMounted(() => this._intFitCustomerMenu());
        onPatched(() => this._intFitCustomerMenu());
    },

    get displayOptions() {
        if (this.props.slots?.dropdownHeader) {
            return !this.props.dropdown || this.isOpened;
        }
        return super.displayOptions;
    },

    get dropdownOptions() {
        const options = super.dropdownOptions;
        if (this._intInCustomerSegment()) {
            // "fit" copies the customer field width onto the menu before it is placed.
            return { ...options, position: "bottom-fit" };
        }
        return options;
    },

    _intInCustomerSegment() {
        let node = this.__owl__?.parent;
        while (node) {
            if (node.component instanceof CustomerSegmentMany2one) {
                return true;
            }
            node = node.parent;
        }
        return false;
    },

    // The menu otherwise grows with the longest name, so the two tabs never
    // share a width. Pin it to the customer field and let the names truncate.
    _intFitCustomerMenu() {
        const menu = this.listRef.el;
        const input = this.inputRef.el;
        if (!menu || !input || !menu.closest(".o_int_sale_customer")) {
            return;
        }
        const field = input.closest(".o_input_dropdown") || input;
        const width = Math.ceil(field.getBoundingClientRect().width);
        if (!width) {
            return;
        }
        menu.style.width = `${width}px`;
        menu.style.minWidth = `${width}px`;
        menu.style.maxWidth = `${width}px`;
    },
});

export class CustomerSegmentMany2one extends PartnerAutoCompleteMany2one {
    static template = "int_sale.CustomerMany2OneField";

    setup() {
        super.setup();
        this.segmentRoot = useRef("segmentRoot");
    }

    get segment() {
        return this.props.record.data.int_customer_segment || "retail";
    }

    async setSegment(segment) {
        if (this.segment === segment) {
            return;
        }
        await this.props.record.update({ int_customer_segment: segment });
        const input = this.segmentRoot.el?.querySelector("input.o-autocomplete--input");
        if (!input) {
            return;
        }
        input.focus();
        input.dispatchEvent(new Event("input", { bubbles: true }));
    }
}

registry.category("fields").add("int_sale_customer", {
    ...buildM2OFieldDescription(CustomerSegmentMany2one),
});
