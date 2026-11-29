import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// The website editor puts one field per row, each with its own label. On the dealer
// application, show each address as one block instead: the street field's label becomes the
// heading, Apt/suite sits under it, and City, State and ZIP share a row (stacked on phones).
// The fields stay ordinary form fields, so the editor still moves, requires and hides them,
// and the conditional visibility on the billing fields keeps working.
//
// Every change is undone when the interaction stops. The website stops interactions before
// the editor opens, so the editor (and what it saves) only ever sees the form as built.
const BLOCKS = [
    {
        title: "Business Address",
        street: "street",
        street2: "street2",
        row: [["city", "City", "col-12 col-sm-6"], ["int_state_id", "", "col-7 col-sm-3"], ["zip", "ZIP", "col-5 col-sm-3"]],
    },
    {
        title: "Billing Address",
        street: "int_billing_street",
        street2: "int_billing_street2",
        row: [
            ["int_billing_city", "City", "col-12 col-sm-6"],
            ["int_billing_state_id", "", "col-7 col-sm-3"],
            ["int_billing_zip", "ZIP", "col-5 col-sm-3"],
        ],
    },
];

function wrapperOf(form, name) {
    return form.querySelector(`.s_website_form_field [name='${name}']`)?.closest(".s_website_form_field") || null;
}

function inputOf(wrapper, name) {
    return wrapper.querySelector(`[name='${name}']`);
}

export class ApplicationAddress extends Interaction {
    static selector = ".s_website_form form[data-model_name='crm.lead']";

    start() {
        // A form saved with the old layout still in it (cleaned by the 19.0.1.10.1 migration):
        // leave it alone rather than nest it again.
        if (this.el.querySelector(".o_int_addr_row, .o_int_appaddr_row")) {
            return;
        }
        for (const block of BLOCKS) {
            this.layout(block);
        }
    }

    // Reversible changes

    setAttr(el, name, value) {
        const before = el.getAttribute(name);
        el.setAttribute(name, value);
        this.registerCleanup(() => {
            if (before === null) {
                el.removeAttribute(name);
            } else {
                el.setAttribute(name, before);
            }
        });
    }

    // The class attribute exactly as it was (spacing and order included), restored on cleanup.
    keepClass(el) {
        this.kept ||= new WeakSet();
        if (this.kept.has(el)) {
            return;
        }
        this.kept.add(el);
        const before = el.getAttribute("class");
        this.registerCleanup(() => {
            if (before === null) {
                el.removeAttribute("class");
            } else {
                el.setAttribute("class", before);
            }
        });
    }

    addClasses(el, ...names) {
        this.keepClass(el);
        el.classList.add(...names);
    }

    removeClasses(el, ...names) {
        this.keepClass(el);
        el.classList.remove(...names);
    }

    setText(el, text) {
        const before = el.textContent;
        el.textContent = text;
        this.registerCleanup(() => {
            el.textContent = before;
        });
    }

    // Move ``el`` to just after ``anchor`` (or into ``parent``), and put it back on cleanup.
    move(el, { after, into }) {
        const parent = el.parentNode;
        const next = el.nextSibling;
        if (after) {
            after.after(el);
        } else {
            into.appendChild(el);
        }
        this.registerCleanup(() => parent.insertBefore(el, next));
    }

    // Layout

    // Labels beside the boxes (Odoo's default) or above them (this site's form styles).
    labelWidthBeside(wrapper, input) {
        const label = wrapper.querySelector(".s_website_form_label");
        if (!label || !label.offsetParent) {
            return 0;
        }
        const labelBox = label.getBoundingClientRect();
        const inputBox = input.getBoundingClientRect();
        return inputBox.left >= labelBox.right - 1 && inputBox.top < labelBox.bottom ? labelBox.width : 0;
    }

    // Keep the field's own label for screen readers, but don't show it. ``keepSpace``: a label
    // beside the box still holds its width, so the box lines up under the one above.
    hideLabel(wrapper, input, keepSpace = false) {
        const label = wrapper.querySelector(".s_website_form_label");
        if (!label) {
            return;
        }
        const text = label.querySelector(".s_website_form_label_content")?.textContent.trim();
        if (text && !input.hasAttribute("aria-label")) {
            this.setAttr(input, "aria-label", text);
        }
        this.addClasses(label, keepSpace ? "o_int_appaddr_label_spacer" : "o_int_appaddr_label_hidden");
    }

    placeholder(input, text) {
        if (text && input.tagName !== "SELECT" && !input.getAttribute("placeholder")) {
            this.setAttr(input, "placeholder", text);
        }
    }

    layout(block) {
        const form = this.el;
        const street = wrapperOf(form, block.street);
        if (!street) {
            return;
        }
        const streetInput = inputOf(street, block.street);
        const besideWidth = this.labelWidthBeside(street, streetInput);
        this.addClasses(street, "o_int_appaddr", "o_int_appaddr_first");
        const label = street.querySelector(".s_website_form_label_content");
        if (label) {
            if (!streetInput.hasAttribute("aria-label")) {
                this.setAttr(streetInput, "aria-label", `${block.title}, street`);
            }
            this.setText(label, block.title);
        }
        this.placeholder(streetInput, "Street address");
        let last = street;

        const street2 = wrapperOf(form, block.street2);
        if (street2) {
            const input = inputOf(street2, block.street2);
            this.hideLabel(street2, input, Boolean(besideWidth));
            this.placeholder(input, "Apt, suite, unit (optional)");
            this.addClasses(street2, "o_int_appaddr", "o_int_appaddr_line");
            this.move(street2, { after: last });
            last = street2;
        }

        const parts = block.row
            .map(([name, hint, cols]) => ({ name, hint, cols, wrapper: wrapperOf(form, name) }))
            .filter((part) => part.wrapper);
        if (!parts.length) {
            return;
        }
        const row = document.createElement("div");
        row.className = "col-12 mb-3 o_int_appaddr_row";
        let cells = row;
        if (besideWidth) {
            const line = document.createElement("div");
            line.className = "row s_col_no_resize s_col_no_bgcolor";
            const spacer = document.createElement("div");
            spacer.className = "col-sm-auto d-none d-sm-block";
            spacer.style.width = `${besideWidth}px`;
            spacer.setAttribute("aria-hidden", "true");
            cells = document.createElement("div");
            cells.className = "col-sm";
            line.append(spacer, cells);
            row.appendChild(line);
        }
        const grid = document.createElement("div");
        grid.className = "row g-2";
        cells.appendChild(grid);
        // Insert the row first, so the cleanups (run last-in, first-out) put each field
        // back before the row is removed.
        this.insert(row, last, "afterend");
        for (const part of parts) {
            const input = inputOf(part.wrapper, part.name);
            this.hideLabel(part.wrapper, input);
            this.placeholder(input, part.hint);
            this.removeClasses(part.wrapper, "col-12", "mb-3");
            this.addClasses(part.wrapper, "o_int_appaddr", "o_int_appaddr_cell", ...part.cols.split(" "));
            this.move(part.wrapper, { into: grid });
        }
    }
}

registry
    .category("public.interactions")
    .add("int_crm_customizations.application_address", ApplicationAddress);
