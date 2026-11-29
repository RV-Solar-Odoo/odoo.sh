import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// The dealer application's State dropdowns come from Odoo's state records, which the website
// editor lists by code with the country after the name ("Alaska (US)"), and with no empty
// choice, so the first state would be sent for anyone who skips it. Show them A to Z by name
// under a blank "State". Empty values aren't posted, so a skipped State stays blank.
// Undone when the interaction stops (before the editor opens), so the saved form is untouched.
export class UsStateSelect extends Interaction {
    static selector = ".s_website_form select:is([name='int_state_id'], [name='int_billing_state_id'])";

    start() {
        const original = [...this.el.childNodes];
        const texts = new Map();
        const options = [...this.el.options];
        const preset = options.find((option) => option.defaultSelected && option.value);
        const states = options.filter((option) => option.value);
        for (const option of states) {
            texts.set(option, option.textContent);
            option.textContent = option.textContent.trim().replace(/\s*\(US\)$/, "");
        }
        states.sort((a, b) => a.textContent.localeCompare(b.textContent));
        const blank = document.createElement("option");
        blank.value = "";
        blank.textContent = "State";
        this.el.replaceChildren(blank, ...states);
        this.el.value = preset ? preset.value : "";
        this.registerCleanup(() => {
            for (const [option, text] of texts) {
                option.textContent = text;
            }
            this.el.replaceChildren(...original);
        });
    }
}

registry
    .category("public.interactions")
    .add("int_crm_customizations.us_state_select", UsStateSelect);
