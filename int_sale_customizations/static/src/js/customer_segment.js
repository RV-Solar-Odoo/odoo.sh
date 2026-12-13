/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { deepEqual } from "@web/core/utils/objects";
import { patch } from "@web/core/utils/patch";
import { useOwnedDialogs } from "@web/core/utils/hooks";
import { SelectCreateDialog } from "@web/views/view_dialogs/select_create_dialog";
import { onMounted, onPatched, useChildSubEnv, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { buildM2OFieldDescription } from "@web/views/fields/many2one/many2one_field";
import {
    PartnerAutoCompleteMany2one,
    PartnerMany2One,
    PartnerMany2XAutocomplete,
} from "@partner_autocomplete/js/partner_autocomplete_many2one";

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

export class CustomerSegmentSearchDialog extends SelectCreateDialog {
    static template = "int_sale.CustomerSegmentSearchDialog";
    static props = {
        ...SelectCreateDialog.props,
        segment: String,
        onSegmentChange: Function,
    };

    setup() {
        super.setup();
        this.segmentState = useState({
            segment: this.props.segment,
            domain: this.props.domain,
            dynamicFilters: this.props.dynamicFilters,
            context: this.props.context,
        });
        useChildSubEnv({
            intCustomerSegment: this.segmentState,
            intSetCustomerSegment: (segment) => this.setSegment(segment),
        });
    }

    get viewProps() {
        return {
            ...super.viewProps,
            context: this.segmentState.context,
            domain: this.segmentState.domain,
            dynamicFilters: this.segmentState.dynamicFilters,
        };
    }

    async setSegment(segment) {
        if (this.segmentState.segment === segment) {
            return;
        }
        const next = await this.props.onSegmentChange(segment);
        this.segmentState.segment = segment;
        this.segmentState.domain = next.domain;
        this.segmentState.dynamicFilters = next.dynamicFilters;
        this.segmentState.context = next.context;
    }
}

export class CustomerSegmentMany2X extends PartnerMany2XAutocomplete {
    static props = {
        ...PartnerMany2XAutocomplete.props,
        intGetSegment: { type: Function, optional: true },
        intSetSegment: { type: Function, optional: true },
    };

    setup() {
        super.setup();
        this.intAddDialog = useOwnedDialogs();
    }

    // The field context still asks Odoo to print the street under a chosen
    // customer. The list itself is only picking a name.
    _intSelectionContext() {
        const context = { ...(this.props.context || {}) };
        delete context.show_address;
        delete context.show_vat;
        return context;
    }

    async search(name) {
        const domain = this.props.getDomain();
        const context = this._intSelectionContext();
        if (
            !this.props.preventMemoization &&
            this.lastEmptySearch &&
            deepEqual(this.lastEmptySearch.domain, domain) &&
            deepEqual(this.lastEmptySearch.context, context) &&
            (name.startsWith(this.lastEmptySearch.name) || name.length < this.props.searchThreshold)
        ) {
            return [];
        }
        const records = await this.orm.call(this.props.resModel, "web_name_search", [], {
            name,
            operator: "ilike",
            domain,
            limit: this.props.searchLimit + 1,
            context,
            specification: this.searchSpecification,
        });
        if (!records.length) {
            this.lastEmptySearch = { context, domain, name };
        }
        return records;
    }

    async _intQuickFilters(request, domain) {
        if (!request) {
            return [];
        }
        const nameGets = await this.orm.call(this.props.resModel, "name_search", [], {
            name: request,
            domain,
            operator: "ilike",
            limit: this.props.searchMoreLimit,
            context: this._intSelectionContext(),
        });
        return [
            {
                description: _t("Quick search: %s", request),
                domain: [["id", "in", nameGets.map((nameGet) => nameGet[0])]],
            },
        ];
    }

    async onSearchMore(request) {
        if (!this.props.intSetSegment) {
            return super.onSearchMore(request);
        }
        const typed = request || "";
        const domain = this.props.getDomain();
        const dynamicFilters = await this._intQuickFilters(typed, domain);
        const fieldString = this.props.fieldString;
        const title =
            fieldString && fieldString.trim() ? _t("Search: %s", fieldString) : _t("Search");
        this.intAddDialog(CustomerSegmentSearchDialog, {
            title,
            noCreate: !this.activeActions.create,
            multiSelect: false,
            resModel: this.props.resModel,
            context: this._intSelectionContext(),
            domain,
            dynamicFilters,
            segment: this.props.intGetSegment(),
            onSegmentChange: async (segment) => {
                await this.props.intSetSegment(segment);
                const nextDomain = this.props.getDomain();
                return {
                    domain: nextDomain,
                    dynamicFilters: await this._intQuickFilters(typed, nextDomain),
                    context: this._intSelectionContext(),
                };
            },
            onSelected: (resIds) => {
                const ids = Array.isArray(resIds) ? resIds : [resIds];
                return this.props.update(ids.map((id) => ({ id })));
            },
            onCreateEdit: () => this.openMany2X({ context: this.props.context }),
            onUnselect: () => this.props.update(),
        });
    }
}

export class CustomerSegmentMany2One extends PartnerMany2One {
    static components = {
        ...PartnerMany2One.components,
        Many2XAutocomplete: CustomerSegmentMany2X,
    };
    static props = {
        ...PartnerMany2One.props,
        intGetSegment: { type: Function, optional: true },
        intSetSegment: { type: Function, optional: true },
    };

    get many2XAutocompleteProps() {
        return {
            ...super.many2XAutocompleteProps,
            intGetSegment: this.props.intGetSegment,
            intSetSegment: this.props.intSetSegment,
        };
    }
}

export class CustomerSegmentMany2one extends PartnerAutoCompleteMany2one {
    static template = "int_sale.CustomerMany2OneField";
    static components = {
        ...PartnerAutoCompleteMany2one.components,
        Many2One: CustomerSegmentMany2One,
    };

    setup() {
        super.setup();
        this.segmentRoot = useRef("segmentRoot");
    }

    get segment() {
        return this.props.record.data.int_customer_segment || "retail";
    }

    get m2oProps() {
        return {
            ...super.m2oProps,
            intGetSegment: () => this.segment,
            intSetSegment: (segment) => this.setSegment(segment, { refresh: false }),
        };
    }

    async setSegment(segment, { refresh = true } = {}) {
        if (this.segment === segment) {
            return;
        }
        await this.props.record.update({ int_customer_segment: segment });
        if (!refresh) {
            return;
        }
        const input = this.segmentRoot.el?.querySelector("input.o-autocomplete--input");
        if (!input) {
            return;
        }
        input.focus();
        input.dispatchEvent(new Event("input", { bubbles: true }));
    }
}

patch(ControlPanel.prototype, {
    setup() {
        super.setup();
        onMounted(() => this._intPlaceCustomerSegment());
        onPatched(() => this._intPlaceCustomerSegment());
    },

    // Sit the tabs under the search box, and no wider than that box.
    _intPlaceCustomerSegment() {
        if (!this.env.intCustomerSegment) {
            return;
        }
        const root = this.root.el;
        if (!root) {
            return;
        }
        const search = root.querySelector(".o_cp_searchview");
        const tabs = root.querySelector(".o_int_customer_segment_tabs");
        if (!search || !tabs) {
            return;
        }
        const searchBox = search.getBoundingClientRect();
        const holder = tabs.parentElement;
        if (!searchBox.width || !holder) {
            return;
        }
        const width = Math.max(Math.floor(searchBox.width) - 8, 180);
        const inset = (searchBox.width - width) / 2;
        const offset = searchBox.left - holder.getBoundingClientRect().left + inset;
        tabs.style.width = `${width}px`;
        tabs.style.marginLeft = `${Math.max(offset, 0)}px`;
    },
});

registry.category("fields").add("int_sale_customer", {
    ...buildM2OFieldDescription(CustomerSegmentMany2one),
});
