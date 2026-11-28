// Customer quote product search. The click posts the product id. The server
// prices the line at MAP or MSRP. This file never reads a wholesale price.

function intQuoteText(tag, className, text) {
    const el = document.createElement(tag);
    if (className) {
        el.className = className;
    }
    el.textContent = text;
    return el;
}

function intQuoteShowResults(form, products) {
    const list = form.querySelector(".js-int-quote-results");
    list.replaceChildren();
    if (!products.length) {
        list.appendChild(intQuoteText("li", "o_int_fav_noresult", "No products found."));
    }
    for (const product of products) {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "o_int_fav_result";
        const img = document.createElement("img");
        img.alt = "";
        img.src = product.image || "";
        button.appendChild(img);
        const label = document.createElement("span");
        label.appendChild(intQuoteText("span", "", product.name || ""));
        if (product.sku) {
            label.appendChild(intQuoteText("small", "", `SKU ${product.sku}`));
        }
        if (product.map_missing) {
            label.appendChild(intQuoteText("small", "", "No MAP, using MSRP"));
        }
        button.appendChild(label);
        const price = document.createElement("span");
        price.className = "o_int_quote_result_price";
        price.appendChild(intQuoteText("strong", "", product.price_label || ""));
        if (product.msrp_label && product.save_label) {
            price.appendChild(intQuoteText("s", "", product.msrp_label));
            price.appendChild(intQuoteText("small", "", `Save ${product.save_label}`));
        }
        button.appendChild(price);
        button.appendChild(intQuoteText("span", "o_int_fav_result_add", "Add"));
        button.addEventListener("click", () => {
            if (!product.id) {
                return;
            }
            form.querySelector(".js-int-quote-product").value = String(product.id);
            form.querySelector(".js-int-quote-add").value = "1";
            const custom = form.querySelector(".js-int-quote-custom");
            if (custom) {
                custom.value = "";
            }
            intQuoteRememberScroll(form);
            form.submit();
        });
        item.appendChild(button);
        list.appendChild(item);
    }
    list.classList.remove("d-none");
}

let intQuoteTimer = 0;
let intQuoteSeq = 0;

document.addEventListener("input", (ev) => {
    const search = ev.target.closest(".js-int-quote-search");
    if (!search) {
        return;
    }
    const form = search.closest(".js-int-quote-edit");
    const term = search.value.trim();
    window.clearTimeout(intQuoteTimer);
    if (term.length < 2) {
        form.querySelector(".js-int-quote-results").classList.add("d-none");
        return;
    }
    intQuoteTimer = window.setTimeout(async () => {
        const seq = ++intQuoteSeq;
        const quoteId = form.dataset.quoteId || "";
        try {
            const response = await fetch(
                `/my/customer-quotes/products?quote_id=${encodeURIComponent(quoteId)}&q=${encodeURIComponent(term)}`,
                { credentials: "same-origin", headers: { Accept: "application/json" } },
            );
            const data = await response.json();
            if (seq === intQuoteSeq) {
                intQuoteShowResults(form, data.products || []);
            }
        } catch {
            // Leave the list as it was; the person can type again.
        }
    }, 250);
});

document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.closest(".js-int-quote-search")) {
        ev.preventDefault();
    }
});

// Live totals on the quote editor. Line totals, Products, Labor and charges, the
// customer total and the dealer's margin follow quantity and price as they change.
// Nothing is saved until Save Quote.

function intQuoteMoney(form, amount) {
    const digits = Number(form.dataset.currencyDigits || 2);
    const number = (Number(amount) || 0).toLocaleString("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
    });
    const symbol = form.dataset.currencySymbol || "";
    // Same as Odoo's monetary widget: symbol and amount joined by a no-break space.
    return form.dataset.currencyPosition === "after" ? `${number} ${symbol}` : `${symbol} ${number}`;
}

function intQuoteExpected(line, basis) {
    const map = Number(line.dataset.map) || 0;
    const msrp = Number(line.dataset.msrp) || 0;
    return basis === "map" && map > 0 ? map : msrp;
}

function intQuoteSame(a, b) {
    return Math.abs((Number(a) || 0) - (Number(b) || 0)) < 0.005;
}

function intQuoteSetAll(form, selector, text) {
    for (const el of form.querySelectorAll(selector)) {
        el.textContent = text;
    }
}

function intQuoteRecompute(form) {
    let products = 0;
    let charges = 0;
    let margin = 0;
    let savings = 0;
    let tax = 0;
    const basis = form.dataset.basis || "map";
    for (const line of form.querySelectorAll(".js-int-quote-line")) {
        const qtyInput = line.querySelector(".js-int-quote-qty");
        const priceInput = line.querySelector(".js-int-quote-price");
        const removeInput = line.querySelector(".js-int-fav-remove-input");
        const qty = Math.max(0, Number(qtyInput && qtyInput.value) || 0);
        const price = Math.max(0, Number(priceInput && priceInput.value) || 0);
        const subtotal = qty * price;
        const subtotalEl = line.querySelector(".js-int-quote-subtotal");
        if (subtotalEl) {
            subtotalEl.textContent = intQuoteMoney(form, subtotal);
        }
        const removed = removeInput && removeInput.value === "1";
        if (line.dataset.product !== "1") {
            if (!removed) {
                charges += subtotal;
                const flag = line.querySelector(".js-int-quote-tax-flag");
                const rate = line.querySelector(".js-int-quote-tax-rate");
                if (flag && flag.value === "1") {
                    tax += subtotal * (Math.max(0, Number(rate && rate.value) || 0) / 100);
                }
            }
            continue;
        }
        const msrp = Number(line.dataset.msrp) || 0;
        const map = Number(line.dataset.map) || 0;
        const showSave = basis === "map" && map > 0 && msrp > price + 0.005;
        const compare = line.querySelector(".js-int-quote-compare");
        if (compare) {
            compare.classList.toggle("d-none", !showSave);
        }
        const save = line.querySelector(".js-int-quote-save");
        if (save && showSave) {
            save.textContent = `Save ${intQuoteMoney(form, msrp - price)}`;
        }
        if (showSave && !removed) {
            savings += (msrp - price) * qty;
        }
        const cost = Number(line.dataset.cost) || 0;
        if (!removed) {
            products += subtotal;
            margin += (price - cost) * qty;
        }
        const marginEl = line.querySelector(".js-int-quote-margin");
        if (marginEl) {
            marginEl.textContent = price ? `${Math.round(((price - cost) / price) * 100)}%` : "0%";
        }
        const below = line.querySelector(".js-int-quote-below");
        if (below) {
            below.classList.toggle("d-none", !(map > 0 && price < map - 0.005));
        }
    }
    intQuoteSetAll(form, ".js-int-quote-products", intQuoteMoney(form, products));
    intQuoteSetAll(form, ".js-int-quote-charges", intQuoteMoney(form, charges));
    intQuoteSetAll(form, ".js-int-quote-save-total", intQuoteMoney(form, savings));
    intQuoteSetAll(form, ".js-int-quote-tax-total", intQuoteMoney(form, tax));
    intQuoteSetAll(form, ".js-int-quote-total", intQuoteMoney(form, products + charges + tax));
    intQuoteSetAll(form, ".js-int-quote-margin-total", intQuoteMoney(form, margin));
    for (const row of form.querySelectorAll(".js-int-quote-save-row")) {
        row.classList.toggle("d-none", savings <= 0.005);
    }
    for (const row of form.querySelectorAll(".js-int-quote-tax-row")) {
        row.classList.toggle("d-none", tax <= 0.005);
    }
}

function intQuoteDirty(form) {
    for (const note of form.querySelectorAll(".js-int-quote-dirty")) {
        note.classList.remove("d-none");
    }
}

document.addEventListener("input", (ev) => {
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form || ev.target.closest(".js-int-quote-search") || ev.target.classList.contains("js-int-quote-dealer")) {
        return;
    }
    if (ev.target.classList.contains("js-int-quote-price")) {
        // A price that equals the quote's MAP/MSRP price stays automatic; anything else was typed.
        const line = ev.target.closest(".js-int-quote-line");
        if (line && line.dataset.product === "1") {
            const basis = form.dataset.basis || "map";
            line.dataset.manual = intQuoteSame(ev.target.value, intQuoteExpected(line, basis)) ? "0" : "1";
        }
    }
    if (ev.target.closest(".js-int-quote-line")) {
        intQuoteRecompute(form);
    }
    intQuoteDirty(form);
});

// The − / + stepper and the bin (favorites.js) change values without an input
// event, so recompute after their click handlers have run.
document.addEventListener("click", (ev) => {
    if (!ev.target.closest("[data-int-step], .js-int-fav-remove")) {
        return;
    }
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    window.setTimeout(() => {
        intQuoteRecompute(form);
        intQuoteDirty(form);
    }, 0);
});

// Show Dealer Info: wholesale, margin and MAP notes stay hidden until the dealer
// turns this on, so a customer looking at the screen sees only their prices.
// It is off each time the page opens.
document.addEventListener("change", (ev) => {
    if (!ev.target.classList.contains("js-int-quote-dealer")) {
        return;
    }
    const form = ev.target.closest(".js-int-quote-edit");
    if (form) {
        form.classList.toggle("o_int_show_dealer", ev.target.checked);
    }
});

// Quote Settings: the preview follows the accent, subheading, footer and logo.

function intQsReadable(hex) {
    // Same rule as the PDF: darken until text reads on white (4.5:1).
    const lum = (h) => {
        const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
            .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    };
    let color = /^#[0-9a-f]{6}$/i.test(hex) ? hex.toLowerCase() : "#1f2433";
    for (let i = 0; i < 20 && 1.05 / (lum(color) + 0.05) < 4.5; i++) {
        color = "#" + [1, 3, 5].map((j) => Math.floor(parseInt(color.slice(j, j + 2), 16) * 0.85).toString(16).padStart(2, "0")).join("");
    }
    return color;
}

function intQsHex(value) {
    const raw = (value || "").trim();
    const hex = raw.startsWith("#") ? raw : `#${raw}`;
    return /^#[0-9a-f]{6}$/i.test(hex) ? hex.toLowerCase() : null;
}

function intQsAccent(form) {
    const picked = form.querySelector(".js-int-qs-accent:checked");
    if (!picked) {
        return null;
    }
    if (picked.value !== "custom") {
        return picked.value;
    }
    return intQsHex(form.querySelector(".js-int-qs-custom").value);
}

function intQsRefresh(form) {
    const preview = form.parentElement.querySelector(".js-int-qs-preview");
    if (!preview) {
        return;
    }
    const accent = intQsAccent(form);
    if (accent) {
        preview.style.setProperty("--int-accent", accent);
        preview.style.setProperty("--int-accent-text", intQsReadable(accent));
    }
    const sub = form.querySelector(".js-int-qs-sub");
    const footer = form.querySelector(".js-int-qs-footer");
    preview.querySelector(".js-int-qs-preview-sub").textContent = sub ? sub.value : "";
    preview.querySelector(".js-int-qs-preview-footer").textContent = footer ? footer.value : "";
}

document.addEventListener("input", (ev) => {
    const form = ev.target.closest(".js-int-qs-form");
    if (!form) {
        return;
    }
    if (ev.target.classList.contains("js-int-qs-custom")) {
        form.querySelector(".js-int-qs-custom-pick").checked = true;
        const hex = intQsHex(ev.target.value);
        const swatch = form.querySelector(".js-int-qs-custom-swatch");
        if (hex && swatch) {
            swatch.style.background = hex;
        }
    }
    intQsRefresh(form);
});

document.addEventListener("change", (ev) => {
    const form = ev.target.closest(".js-int-qs-form");
    if (!form) {
        return;
    }
    if (ev.target.classList.contains("js-int-qs-logo")) {
        const file = ev.target.files && ev.target.files[0];
        const img = form.parentElement.querySelector(".js-int-qs-preview-logo");
        if (file && img && /^image\/(png|jpeg|webp)$/.test(file.type)) {
            img.src = URL.createObjectURL(file);
            img.classList.remove("d-none");
        }
    }
    intQsRefresh(form);
});

// Keep the page where it was after Add, and reopen the fee panel after Add fee.

const INT_QUOTE_SCROLL = "int-quote-scroll";
const INT_QUOTE_FEES = "int-quote-fees-open";

function intQuoteRememberScroll(form) {
    const id = form && form.dataset.quoteId;
    if (!id) {
        return;
    }
    try {
        sessionStorage.setItem(INT_QUOTE_SCROLL, JSON.stringify({ id, y: window.scrollY }));
    } catch {
        // Private mode can block storage. The page still saves.
    }
}

function intQuoteFees(details) {
    const open = Boolean(details.open);
    const summary = details.querySelector(".js-int-quote-fees-summary");
    if (summary) {
        summary.textContent = open ? "Hide labor and other charges" : "Add labor and other charges";
    }
    for (const field of details.querySelectorAll("input, .js-int-quote-fee-add")) {
        if (field.classList.contains("js-int-quote-tax-rate")) {
            const flag = details.querySelector(".js-int-quote-tax-flag");
            field.disabled = !open || !flag || flag.value !== "1";
            continue;
        }
        field.disabled = !open;
    }
}

function intQuoteRestore() {
    const form = document.querySelector(".js-int-quote-edit");
    if (!form) {
        return;
    }
    const id = form.dataset.quoteId || "";
    try {
        if (sessionStorage.getItem(INT_QUOTE_FEES) === id) {
            const details = form.querySelector(".js-int-quote-fees");
            if (details) {
                details.open = true;
                intQuoteFees(details);
            }
            sessionStorage.removeItem(INT_QUOTE_FEES);
        }
        const raw = sessionStorage.getItem(INT_QUOTE_SCROLL);
        if (raw) {
            const saved = JSON.parse(raw);
            if (saved && String(saved.id) === id) {
                window.scrollTo(0, Number(saved.y) || 0);
            }
            sessionStorage.removeItem(INT_QUOTE_SCROLL);
        }
    } catch {
        // Ignore a bad stored value.
    }
}

document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    intQuoteRememberScroll(form);
    const submitter = ev.submitter;
    if (submitter && submitter.name === "intent" && submitter.value === "custom") {
        try {
            sessionStorage.setItem(INT_QUOTE_FEES, form.dataset.quoteId || "");
        } catch {
            // The fee still saves; the panel just starts closed.
        }
    }
});

document.addEventListener("toggle", (ev) => {
    if (ev.target.classList && ev.target.classList.contains("js-int-quote-fees")) {
        intQuoteFees(ev.target);
    }
}, true);

document.addEventListener("click", (ev) => {
    const button = ev.target.closest(".js-int-quote-taxable");
    if (!button) {
        return;
    }
    const scope = button.closest(".js-int-quote-line, .js-int-quote-fees");
    if (!scope) {
        return;
    }
    const flag = scope.querySelector(".js-int-quote-tax-flag");
    const rate = scope.querySelector(".js-int-quote-tax-rate");
    const on = !(flag && flag.value === "1");
    if (flag) {
        flag.value = on ? "1" : "0";
    }
    button.setAttribute("aria-pressed", on ? "true" : "false");
    if (rate) {
        rate.disabled = !on || (scope.classList.contains("js-int-quote-fees") && !scope.open);
    }
    const form = button.closest(".js-int-quote-edit");
    if (form && button.closest(".js-int-quote-line")) {
        intQuoteRecompute(form);
        intQuoteDirty(form);
    }
});

// First-visit quick start. Without JavaScript every step and Got it / Skip still show.

const INT_QUOTE_TUTORIAL_STEP = "int-quote-tutorial-step";

function intQuoteTutorialShow(card, step) {
    const steps = [...card.querySelectorAll(".js-int-quote-tutorial-step")];
    const index = Math.max(0, Math.min(step, steps.length - 1));
    steps.forEach((el, i) => el.classList.toggle("d-none", i !== index));
    card.querySelector(".js-int-quote-tutorial-back").classList.toggle("d-none", index === 0);
    const last = index === steps.length - 1;
    card.querySelector(".js-int-quote-tutorial-next").classList.toggle("d-none", last);
    card.querySelector(".js-int-quote-tutorial-done").classList.toggle("d-none", !last);
    try {
        sessionStorage.setItem(INT_QUOTE_TUTORIAL_STEP, String(index));
    } catch {
        // The steps still move; they just restart at the first one next page.
    }
}

function intQuoteTutorialStart() {
    for (const card of document.querySelectorAll(".js-int-quote-tutorial")) {
        if (card.classList.contains("d-none")) {
            continue;
        }
        let step = 0;
        try {
            step = Number(sessionStorage.getItem(INT_QUOTE_TUTORIAL_STEP)) || 0;
        } catch {
            step = 0;
        }
        intQuoteTutorialShow(card, step);
    }
}

document.addEventListener("click", (ev) => {
    const open = ev.target.closest(".js-int-quote-tutorial-open");
    if (open) {
        const card = open.closest(".o_int_quote").querySelector(".js-int-quote-tutorial");
        if (card) {
            card.classList.remove("d-none");
            intQuoteTutorialShow(card, 0);
        }
        return;
    }
    const card = ev.target.closest(".js-int-quote-tutorial");
    if (!card) {
        return;
    }
    const steps = card.querySelectorAll(".js-int-quote-tutorial-step");
    const current = [...steps].findIndex((el) => !el.classList.contains("d-none"));
    if (ev.target.closest(".js-int-quote-tutorial-next")) {
        intQuoteTutorialShow(card, current + 1);
    } else if (ev.target.closest(".js-int-quote-tutorial-back")) {
        intQuoteTutorialShow(card, current - 1);
    }
});

document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-int-quote-tutorial-form");
    if (!form) {
        return;
    }
    ev.preventDefault();
    const body = new FormData(form);
    fetch(form.action, {
        method: "POST",
        body,
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest" },
    }).then((response) => {
        if (!response.ok && response.status !== 204) {
            throw new Error("tutorial");
        }
        form.closest(".js-int-quote-tutorial").classList.add("d-none");
        try {
            sessionStorage.removeItem(INT_QUOTE_TUTORIAL_STEP);
        } catch {
            // Hidden either way.
        }
    }).catch(() => {
        form.submit();
    });
});

function intQuoteBoot() {
    if ("scrollRestoration" in history) {
        history.scrollRestoration = "manual";
    }
    intQuoteRestore();
    intQuoteTutorialStart();
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", intQuoteBoot);
} else {
    intQuoteBoot();
}
