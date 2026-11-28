import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// The website editor puts one field per row, each with its own label. On the dealer
// application, show each address as one block instead: the street field's label becomes the
// heading, Apt/suite sits under it, and City, State and ZIP share a row (stacked on phones).
// The fields stay ordinary form fields, so the editor still moves, requires and hides them,
// and the conditional visibility on the billing fields keeps working. Runs on the live page
// only, never in the editor, so the saved form is untouched.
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

// Keep the field's own label for screen readers, but don't show it. ``keepSpace``: a label on
// the left still holds its column, so the box lines up under the one above.
function hideLabel(wrapper, input, keepSpace = false) {
    const label = wrapper.querySelector(".s_website_form_label");
    const text = label?.querySelector(".s_website_form_label_content")?.textContent.trim();
    if (text && !input.getAttribute("aria-label")) {
        input.setAttribute("aria-label", text);
    }
    const side = label?.classList.contains("col-sm-auto");
    label?.classList.add(keepSpace && side ? "o_int_addr_label_spacer" : "o_int_addr_label_hidden");
}

function placeholder(input, text) {
    if (text && input.tagName !== "SELECT" && !input.placeholder) {
        input.placeholder = text;
    }
}

export class ApplicationAddress extends Interaction {
    static selector = ".s_website_form form[data-model_name='crm.lead']";

    start() {
        for (const block of BLOCKS) {
            this.layout(block);
        }
    }

    layout(block) {
        const form = this.el;
        const street = wrapperOf(form, block.street);
        if (!street || street.classList.contains("o_int_addr")) {
            return;
        }
        street.classList.add("o_int_addr", "o_int_addr_first");
        const streetInput = inputOf(street, block.street);
        const label = street.querySelector(".s_website_form_label_content");
        if (label) {
            if (!streetInput.getAttribute("aria-label")) {
                streetInput.setAttribute("aria-label", `${block.title}, street`);
            }
            label.textContent = block.title;
        }
        placeholder(streetInput, "Street address");
        // Labels on the left: the block's other lines line up under the street box.
        const sideLabel = street.querySelector(":scope > .row > .s_website_form_label");
        let last = street;

        const street2 = wrapperOf(form, block.street2);
        if (street2) {
            const input = inputOf(street2, block.street2);
            hideLabel(street2, input, true);
            placeholder(input, "Apt, suite, unit (optional)");
            street2.classList.add("o_int_addr", "o_int_addr_line");
            last.after(street2);
            last = street2;
        }

        const parts = block.row
            .map(([name, hint, cols]) => ({ name, hint, cols, wrapper: wrapperOf(form, name) }))
            .filter((part) => part.wrapper);
        if (!parts.length) {
            return;
        }
        const row = document.createElement("div");
        row.className = "col-12 mb-3 o_int_addr_row";
        let cells = row;
        if (sideLabel) {
            const line = document.createElement("div");
            line.className = "row s_col_no_resize s_col_no_bgcolor";
            const spacer = document.createElement("div");
            spacer.className = "col-sm-auto d-none d-sm-block";
            spacer.style.width = sideLabel.style.width || "200px";
            spacer.setAttribute("aria-hidden", "true");
            cells = document.createElement("div");
            cells.className = "col-sm";
            line.append(spacer, cells);
            row.appendChild(line);
        }
        const grid = document.createElement("div");
        grid.className = "row g-2";
        cells.appendChild(grid);
        for (const part of parts) {
            const input = inputOf(part.wrapper, part.name);
            hideLabel(part.wrapper, input);
            placeholder(input, part.hint);
            part.wrapper.classList.remove("col-12", "mb-3");
            part.wrapper.classList.add("o_int_addr", "o_int_addr_cell", ...part.cols.split(" "));
            grid.appendChild(part.wrapper);
        }
        last.after(row);
    }
}

registry
    .category("public.interactions")
    .add("int_crm_customizations.application_address", ApplicationAddress);
