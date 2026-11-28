import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// The dealer application's State dropdowns come from Odoo's state records, which the website
// editor lists by code with the country after the name ("Alaska (US)"), and with no empty
// choice, so the first state would be sent for anyone who skips it. Show them A to Z by name
// under "Choose a state". Empty values aren't posted, so a skipped State stays blank.
export class UsStateSelect extends Interaction {
    static selector = ".s_website_form select:is([name='int_state_id'], [name='int_billing_state_id'])";

    start() {
        const options = [...this.el.options];
        const preset = options.find((option) => option.defaultSelected && option.value);
        const states = options.filter((option) => option.value);
        const blank = document.createElement("option");
        blank.value = "";
        blank.textContent = "Choose a state";
        for (const option of states) {
            option.textContent = option.textContent.trim().replace(/\s*\(US\)$/, "");
        }
        states.sort((a, b) => a.textContent.localeCompare(b.textContent));
        this.el.replaceChildren(blank, ...states);
        this.el.value = preset ? preset.value : "";
    }
}

registry
    .category("public.interactions")
    .add("int_crm_customizations.us_state_select", UsStateSelect);
