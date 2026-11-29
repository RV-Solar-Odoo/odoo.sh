import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import { CustomerAddress } from "@portal/interactions/address";
import { Form } from "@website/snippets/s_website_form/form";

let enabledPromise;

function placesEnabled() {
    enabledPromise ||= rpc("/website/places/config")
        .then((result) => Boolean(result && result.enabled))
        .catch(() => false);
    return enabledPromise;
}

function sessionToken() {
    if (crypto.randomUUID) {
        return crypto.randomUUID();
    }
    return "00000000-0000-4000-8000-000000000000";
}

// The field names of one address on a form. Checkout and the account page use Odoo's own
// names; the dealer application also has a billing address and US-only State dropdowns
// (int_crm_customizations), whose country is always the US.
const BLOCKS = [
    {
        street: "street",
        street2: "street2",
        city: "city",
        zip: "zip",
        state: ["state_id", "int_state_id"],
        country: "country_id",
        usOnly: "int_state_id",
    },
    {
        street: "int_billing_street",
        street2: "int_billing_street2",
        city: "int_billing_city",
        zip: "int_billing_zip",
        state: ["int_billing_state_id"],
        country: "int_billing_country_id",
        usOnly: "int_billing_state_id",
    },
];

// Checkout, the customer account, and any website form with a street field.
// ``soft``: website forms only warn when Google can't confirm the address, and never stop the send.
async function attachPlaces(interaction, form, root, { soft = false } = {}) {
    const blocks = BLOCKS.filter((names) => form?.querySelector(`input[name='${names.street}']`));
    if (!blocks.length) {
        return [];
    }
    if (!(await interaction.waitFor(placesEnabled()))) {
        return [];
    }
    return blocks.map((names) => new Places(interaction, form, root || form, names, soft));
}

class Places {
    constructor(interaction, form, root, names, soft) {
        this.interaction = interaction;
        this.form = form;
        this.root = root;
        this.names = names;
        this.soft = soft;
        this.street = this.field(names.street);
        this.session = sessionToken();
        this.accepted = "";
        this.checked = "";
        this.suggestSeq = 0;
        this.checkSeq = 0;
        // Odoo's own autocomplete already draws a menu when this is "1".
        this.suggesting = this.street.dataset.autocompleteEnabled !== "1";
        this.interaction.addListener(this.street, "input", () => this.onType());
        if (this.suggesting) {
            const autocomplete = this.street.getAttribute("autocomplete");
            const host = this.street.parentElement;
            const hadClass = host.classList.contains("int-places-field");
            this.street.autocomplete = "off";
            host.classList.add("int-places-field");
            this.interaction.addListener(this.street, "blur", () => {
                setTimeout(() => this.closeMenu(), 200);
            });
            // Put the field back as it was when the interaction stops (the website editor
            // opening), so none of this is saved into the page.
            this.interaction.registerCleanup(() => {
                if (autocomplete === null) {
                    this.street.removeAttribute("autocomplete");
                } else {
                    this.street.setAttribute("autocomplete", autocomplete);
                }
                if (!hadClass) {
                    host.classList.remove("int-places-field");
                }
            });
        }
        this.interaction.registerCleanup(() => {
            clearTimeout(this.timer);
            clearTimeout(this.checkTimer);
            this.closeMenu();
            this.street.classList.remove("is-invalid");
            this.street.parentElement?.querySelectorAll(".int-places-note, .int-places-soft").forEach((el) => el.remove());
        });
        if (this.soft) {
            // Check once the visitor has left the address, not on Send.
            for (const name of this.fieldNames()) {
                const el = this.field(name);
                if (el) {
                    this.interaction.addListener(el, "focusout", () => this.scheduleCheck());
                }
            }
        }
    }

    field(name) {
        const form = this.form;
        const names = Array.isArray(name) ? name : [name];
        for (const one of names) {
            const el = form.querySelector(`[name='${one}']`);
            if (el) {
                return el;
            }
        }
        return null;
    }

    fieldNames() {
        const names = this.names;
        return [names.street, names.street2, names.city, names.zip, ...names.state, names.country];
    }

    stateField() {
        return this.field(this.names.state);
    }

    countryField() {
        return this.field(this.names.country);
    }

    usOnly() {
        return Boolean(this.form.querySelector(`[name='${this.names.usOnly}']`));
    }

    onType() {
        this.accepted = "";
        this.street.classList.remove("is-invalid");
        if (!this.soft) {
            const host = this.root.querySelector("#errors")
                || this.street.parentElement.querySelector(".int-places-note");
            host?.replaceChildren();
        }
        if (!this.suggesting) {
            return;
        }
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.suggest(), 300);
    }

    async suggest() {
        this.closeMenu();
        const partial = this.street.value.trim();
        if (partial.length < 3) {
            return;
        }
        const seq = ++this.suggestSeq;
        let result;
        try {
            result = await this.interaction.waitFor(rpc("/website/places/suggest", {
                partial,
                country_code: this.countryCode(),
                session_token: this.session,
            }));
        } catch {
            return;
        }
        if (seq !== this.suggestSeq || !this.street.isConnected) {
            return;
        }
        const rows = (result && result.results) || [];
        if (!rows.length) {
            return;
        }
        const menu = document.createElement("ul");
        menu.className = "int-places-menu";
        menu.setAttribute("role", "listbox");
        for (const row of rows) {
            const item = document.createElement("li");
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = row.label;
            button.addEventListener("mousedown", (event) => event.preventDefault());
            button.addEventListener("click", () => this.choose(row.place_id));
            item.appendChild(button);
            menu.appendChild(item);
        }
        const credit = document.createElement("li");
        credit.className = "int-places-credit";
        credit.textContent = "Powered by Google";
        menu.appendChild(credit);
        this.street.parentElement.appendChild(menu);
        this.menu = menu;
    }

    async choose(placeId) {
        this.closeMenu();
        let result;
        try {
            result = await this.interaction.waitFor(rpc("/website/places/details", {
                place_id: placeId,
                session_token: this.session,
            }));
        } catch {
            return;
        }
        this.session = sessionToken();
        if (result && result.address) {
            await this.apply(result.address);
            if (this.soft) {
                // Picked from Google's own list: nothing to warn about.
                clearTimeout(this.checkTimer);
                this.checked = this.key();
                this.softNote()?.remove();
            }
        }
    }

    closeMenu() {
        this.menu?.remove();
        this.menu = null;
    }

    countryCode() {
        if (this.usOnly()) {
            return "US";
        }
        return this.countryField()?.selectedOptions?.[0]?.getAttribute("code") || "";
    }

    payload() {
        const country = this.countryField();
        const state = this.stateField();
        const value = (name) => this.field(name)?.value || "";
        const usOnly = this.usOnly();
        return {
            street: value(this.names.street).trim(),
            street2: value(this.names.street2).trim(),
            city: value(this.names.city).trim(),
            zip_code: value(this.names.zip).trim(),
            country_id: usOnly ? "" : country?.value || "",
            state_id: state?.value || "",
            country_code: usOnly ? "US" : country?.selectedOptions?.[0]?.getAttribute("code") || "",
            state_name: state?.value ? state.selectedOptions?.[0]?.textContent?.trim() || "" : "",
        };
    }

    key() {
        const values = this.payload();
        return [values.street, values.street2, values.city, values.zip_code, values.country_id, values.state_id].join("|");
    }

    hidden() {
        const street = this.street;
        if (street.disabled) {
            return true;
        }
        if (this.soft) {
            // Website forms hide conditional fields (Billing Address Is Different) with d-none.
            return !street.offsetParent;
        }
        const parent = street.closest("#div_street") || street.parentElement;
        return parent && parent.style && parent.style.display === "none";
    }

    host() {
        return this.root.querySelector("#errors")
            || this.root.querySelector("#s_website_form_result, #o_website_form_result")
            || this.note();
    }

    note() {
        let note = this.street.parentElement.querySelector(".int-places-note");
        if (!note) {
            note = document.createElement("div");
            note.className = "int-places-note";
            this.street.parentElement.appendChild(note);
        }
        return note;
    }

    async apply(address) {
        const names = this.names;
        const set = (name, value) => {
            const el = this.field(name);
            if (value && el) {
                el.value = value;
            }
        };
        set(names.street, address.street);
        set(names.street2, address.street2);
        set(names.city, address.city);
        set(names.zip, address.zip_code);
        const country = this.countryField();
        if (!this.usOnly() && address.country_id && country && String(country.value) !== String(address.country_id)) {
            country.value = String(address.country_id);
            if (this.interaction.onChangeCountry) {
                await this.interaction.onChangeCountry();
            } else {
                country.dispatchEvent(new Event("change", { bubbles: true }));
            }
        }
        const state = this.stateField();
        if (address.state_id && state?.options) {
            const value = String(address.state_id);
            if ([...state.options].some((option) => option.value === value)) {
                state.value = value;
                state.dispatchEvent(new Event("change", { bubbles: true }));
            }
        }
    }

    show(message, address) {
        const host = this.host();
        host.replaceChildren();
        const text = document.createElement("h5");
        text.className = "text-danger";
        text.textContent = message;
        host.appendChild(text);
        if (!address) {
            return;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-primary btn-sm";
        button.textContent = "Use this address";
        this.interaction.addListener(button, "click", async () => {
            button.disabled = true;
            await this.apply(address);
            this.accepted = this.key();
            host.replaceChildren();
            if (this.interaction.saveAddress) {
                this.interaction.saveAddress(new Event("click"));
            } else {
                this.interaction.send();
            }
        });
        host.appendChild(button);
    }

    async allowSubmit() {
        if (this.soft) {
            return true;
        }
        if (this.hidden() || !this.street.value.trim()) {
            return true;
        }
        if (this.accepted && this.accepted === this.key()) {
            return true;
        }
        let result;
        try {
            result = await this.interaction.waitFor(rpc("/website/places/validate", this.payload()));
        } catch {
            return this.form.isConnected;
        }
        if (!result || !result.enabled || result.status === "unavailable" || result.status === "accept") {
            if (result && result.status === "accept" && result.address) {
                await this.apply(result.address);
            }
            this.host().replaceChildren();
            this.accepted = this.key();
            return true;
        }
        this.street.classList.add("is-invalid");
        this.show(result.message, result.status === "confirm" ? result.address : null);
        return false;
    }

    // Soft check (website forms): a quiet note under the street, never a block.

    scheduleCheck() {
        clearTimeout(this.checkTimer);
        this.checkTimer = setTimeout(() => this.check(), 600);
    }

    async check() {
        if (this.hidden() || !this.street.value.trim()) {
            this.softNote()?.remove();
            return;
        }
        // Wait until the visitor has left the address, so the note doesn't appear mid-typing.
        const active = document.activeElement;
        if (this.fieldNames().some((name) => this.field(name) === active)) {
            return;
        }
        const key = this.key();
        if (key === this.checked) {
            return;
        }
        const seq = ++this.checkSeq;
        let result;
        try {
            result = await this.interaction.waitFor(rpc("/website/places/validate", this.payload()));
        } catch {
            return;
        }
        if (seq !== this.checkSeq || !this.street.isConnected || key !== this.key()) {
            return;
        }
        this.checked = key;
        if (!result || !result.enabled || result.status === "unavailable" || result.status === "accept") {
            this.softNote()?.remove();
            return;
        }
        this.showSoft(result.status === "confirm" ? result : null);
    }

    softNote(create = false) {
        let note = this.street.parentElement.querySelector(".int-places-soft");
        if (!note && create) {
            note = document.createElement("div");
            note.className = "form-text int-places-soft";
            note.setAttribute("role", "status");
            this.street.parentElement.appendChild(note);
        }
        return note;
    }

    showSoft(suggestion) {
        const note = this.softNote(true);
        note.replaceChildren();
        const text = document.createElement("span");
        text.textContent = suggestion && suggestion.formatted
            ? `Google couldn't confirm this address. Did you mean ${suggestion.formatted}? `
            : "Google couldn't confirm this address. You can still send it as typed.";
        note.appendChild(text);
        if (!suggestion || !suggestion.address) {
            return;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-link p-0 align-baseline int-places-use";
        button.textContent = "Use this address";
        this.interaction.addListener(button, "click", async () => {
            await this.apply(suggestion.address);
            this.checked = this.key();
            note.remove();
        });
        note.appendChild(button);
    }
}

patch(CustomerAddress.prototype, {
    setup() {
        super.setup();
        this._intPlaces = [];
    },
    // Listeners can only be added once the interaction has started.
    start() {
        super.start();
        this._intPlacesReady = attachPlaces(this, this.addressForm, this.el)
            .then((places) => {
                this._intPlaces = places;
            })
            .catch(() => {
                this._intPlaces = [];
            });
    },
    async saveAddress(ev) {
        await this._intPlacesReady;
        for (const places of this._intPlaces) {
            if (!(await places.allowSubmit())) {
                return;
            }
        }
        return super.saveAddress(ev);
    },
});

patch(Form.prototype, {
    setup() {
        super.setup();
        this._intPlaces = [];
    },
    start() {
        super.start();
        // Website forms (the dealer application) suggest and warn, but never stop the send.
        this._intPlacesReady = attachPlaces(this, this.el, this.el, { soft: true })
            .then((places) => {
                this._intPlaces = places;
            })
            .catch(() => {
                this._intPlaces = [];
            });
    },
});
