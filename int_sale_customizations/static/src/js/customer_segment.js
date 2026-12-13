/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { buildM2OFieldDescription } from "@web/views/fields/many2one/many2one_field";
import { PartnerAutoCompleteMany2one } from "@partner_autocomplete/js/partner_autocomplete_many2one";

// An empty wholesale list would otherwise hide the menu, and the tabs with it.
patch(AutoComplete.prototype, {
    get displayOptions() {
        if (this.props.slots?.dropdownHeader) {
            return !this.props.dropdown || this.isOpened;
        }
        return super.displayOptions;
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
