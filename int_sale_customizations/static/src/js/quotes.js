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
        img.loading = "lazy";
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
        if (product.msrp_label) {
            price.appendChild(intQuoteText("s", "", product.msrp_label));
        }
        button.appendChild(price);
        button.appendChild(intQuoteText("span", "o_int_fav_result_add", "Add"));
        button.addEventListener("click", () => {
            if (!product.id) {
                return;
            }
            intQuoteAddProduct(form, product.id);
        });
        item.appendChild(button);
        list.appendChild(item);
    }
    list.classList.remove("d-none");
    form.classList.add("o_int_quote_searching");
}

let intQuoteTimer = 0;
let intQuoteSeq = 0;

// Clicking into the search box opens a list of products straight away; typing filters it.
function intQuoteSearch(search, delay) {
    const form = search.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    const term = search.value.trim();
    window.clearTimeout(intQuoteTimer);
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
    }, delay);
}

function intQuoteHideResults(except) {
    for (const list of document.querySelectorAll(".js-int-quote-results")) {
        if (list !== except) {
            list.classList.add("d-none");
            list.closest(".js-int-quote-edit")?.classList.remove("o_int_quote_searching");
        }
    }
}

const intQuotePhone = window.matchMedia("(max-width: 767.98px)");

document.addEventListener("input", (ev) => {
    const search = ev.target.closest(".js-int-quote-search");
    if (search) {
        intQuoteSearch(search, 250);
    }
});

document.addEventListener("focusin", (ev) => {
    const search = ev.target.closest(".js-int-quote-search");
    if (search) {
        intQuoteSearch(search, 0);
        // Phones: bring the box to the top of the screen, so the list has room above the keyboard.
        if (intQuotePhone.matches) {
            window.setTimeout(() => {
                search.closest(".o_int_quote_search")?.scrollIntoView({ block: "start", behavior: "smooth" });
            }, 250);
        }
    }
});

// Done (phones): close the list and the keyboard.
document.addEventListener("click", (ev) => {
    const done = ev.target.closest(".js-int-quote-search-done");
    if (!done) {
        return;
    }
    ev.preventDefault();
    done.closest(".o_int_quote_search")?.querySelector(".js-int-quote-search")?.blur();
    intQuoteHideResults(null);
});

// Clicking anywhere else, or Escape, closes the list.
document.addEventListener("click", (ev) => {
    if (ev.target.closest(".js-int-quote-search, .js-int-quote-results")) {
        return;
    }
    intQuoteHideResults(null);
});

document.addEventListener("keydown", (ev) => {
    if (!ev.target.closest(".js-int-quote-search")) {
        return;
    }
    if (ev.key === "Enter") {
        ev.preventDefault();
    } else if (ev.key === "Escape") {
        intQuoteHideResults(null);
    }
});

// Live totals on the quote editor. Line totals, Products, Labor and charges, the
// customer total and the dealer's margin follow quantity and price as they change.
// Nothing is stored until Save, Download PDF, or Add to cart. Download PDF
// saves first, then opens the PDF in a new tab, so the file matches the screen.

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

function intQuoteExpected(form, line, basis) {
    const map = Number(line.dataset.map) || 0;
    const msrp = Number(line.dataset.msrp) || 0;
    if (basis === "discount") {
        const percent = Math.min(100, Math.max(0, Number(form.dataset.discount) || 0));
        const digits = Number(form.dataset.currencyDigits || 2);
        const factor = 10 ** digits;
        return Math.round((msrp * (1 - percent / 100)) * factor) / factor;
    }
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
    let tax = 0;
    let pricedApart = false;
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
        if (!removed && Math.abs(price - msrp) > 0.005) {
            pricedApart = true;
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
    intQuoteSetAll(form, ".js-int-quote-tax-total", intQuoteMoney(form, tax));
    intQuoteSetAll(form, ".js-int-quote-total", intQuoteMoney(form, products + charges + tax));
    intQuoteSetAll(form, ".js-int-quote-margin-total", intQuoteMoney(form, margin));
    for (const row of form.querySelectorAll(".js-int-quote-tax-row")) {
        row.classList.toggle("d-none", tax <= 0.005);
    }
    const lines = form.querySelector(".js-int-quote-lines");
    if (lines) {
        lines.classList.toggle("o_int_quote_msrp_only", !pricedApart);
    }
}

// Save button: "dirty" (blue Save), "saving" (blue Saving..., disabled) or "saved"
// (grey Saved with a check, disabled).
function intQuoteSaveState(form, state) {
    const button = form.querySelector(".js-int-quote-save");
    if (!button) {
        return;
    }
    const label = button.querySelector(".js-int-quote-save-label");
    if (label) {
        label.textContent = { dirty: "Save", saving: "Saving\u2026", saved: "Saved" }[state];
    }
    button.classList.toggle("is-saved", state === "saved");
    button.disabled = state !== "dirty";
}

function intQuoteDirty(form) {
    form.dataset.dirty = "1";
    intQuoteSaveState(form, "dirty");
    form.dataset.dirtyAt = String(Date.now());
    const note = form.querySelector(".js-int-quote-saved");
    if (note) {
        note.textContent = "";
    }
    if (form.dataset.armed !== "1") {
        history.pushState({ intQuoteGuard: 1 }, "");
        form.dataset.armed = "1";
    }
}

function intQuoteMarkClean(form) {
    form.dataset.dirty = "";
    form.dataset.added = "";
    intQuoteSaveState(form, "saved");
}

document.addEventListener("input", (ev) => {
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form || !intQuoteShouldSave(ev.target)) {
        return;
    }
    if (ev.target.classList.contains("js-int-quote-price")) {
        // A price that equals the quote's MAP/MSRP price stays automatic; anything else was typed.
        const line = ev.target.closest(".js-int-quote-line");
        if (line && line.dataset.product === "1") {
            const basis = form.dataset.basis || "map";
            line.dataset.manual = intQuoteSame(ev.target.value, intQuoteExpected(form, line, basis)) ? "0" : "1";
        }
    }
    if (ev.target.closest(".js-int-quote-line")) {
        intQuoteRecompute(form);
    }
    intQuoteDirty(form);
});

// Customer price in the settings bar: MAP, MSRP or % off MSRP. Every product line whose
// price was not typed by hand follows it on the page. Save stores the basis and prices.
function intQuoteApplyBasis(form) {
    const picked = form.querySelector(".js-int-quote-basis:checked");
    const basis = picked ? picked.value : form.dataset.basis || "map";
    const percentInput = form.querySelector(".js-int-quote-discount");
    const box = form.querySelector(".js-int-quote-pct");
    if (box) {
        box.classList.toggle("d-none", basis !== "discount");
    }
    form.dataset.basis = basis;
    if (percentInput) {
        form.dataset.discount = String(Math.min(100, Math.max(0, Number(percentInput.value) || 0)));
    }
    const digits = Number(form.dataset.currencyDigits || 2);
    for (const line of form.querySelectorAll(".js-int-quote-line")) {
        if (line.dataset.product !== "1" || line.dataset.manual === "1") {
            continue;
        }
        const price = line.querySelector(".js-int-quote-price");
        if (price) {
            price.value = intQuoteExpected(form, line, basis).toFixed(digits);
        }
    }
    intQuoteRecompute(form);
}

document.addEventListener("change", (ev) => {
    if (!ev.target.classList.contains("js-int-quote-basis")) {
        return;
    }
    const form = ev.target.closest(".js-int-quote-edit");
    if (form) {
        intQuoteApplyBasis(form);
        intQuoteDirty(form);
        if (ev.target.value === "discount") {
            const percent = form.querySelector(".js-int-quote-discount");
            if (percent) {
                percent.focus();
            }
        }
    }
});

document.addEventListener("input", (ev) => {
    if (!ev.target.classList.contains("js-int-quote-discount")) {
        return;
    }
    const form = ev.target.closest(".js-int-quote-edit");
    if (form) {
        intQuoteApplyBasis(form);
    }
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

// Show My Price starts on. Turning it off hides wholesale, margin and MAP notes.
document.addEventListener("change", (ev) => {
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    if (ev.target.classList.contains("js-int-quote-dealer")) {
        form.classList.toggle("o_int_show_dealer", ev.target.checked);
        intQuoteDirty(form);
        return;
    }
    if (!intQuoteShouldSave(ev.target)) {
        return;
    }
    if (ev.target.closest(".js-int-quote-line")) {
        intQuoteRecompute(form);
    }
    intQuoteDirty(form);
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

function intQsHsvToHex(hue, sat, val) {
    const h = ((Number(hue) % 360) + 360) % 360;
    const s = Math.min(1, Math.max(0, Number(sat) || 0));
    const v = Math.min(1, Math.max(0, Number(val) || 0));
    const c = v * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m = v - c;
    let r = 0;
    let g = 0;
    let b = 0;
    if (h < 60) {
        r = c; g = x;
    } else if (h < 120) {
        r = x; g = c;
    } else if (h < 180) {
        g = c; b = x;
    } else if (h < 240) {
        g = x; b = c;
    } else if (h < 300) {
        r = x; b = c;
    } else {
        r = c; b = x;
    }
    const part = (n) => Math.round((n + m) * 255).toString(16).padStart(2, "0");
    return `#${part(r)}${part(g)}${part(b)}`;
}

function intQsHexToHsv(hex) {
    const r = parseInt(hex.slice(1, 3), 16) / 255;
    const g = parseInt(hex.slice(3, 5), 16) / 255;
    const b = parseInt(hex.slice(5, 7), 16) / 255;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const d = max - min;
    let h = 0;
    if (d) {
        if (max === r) {
            h = ((g - b) / d) % 6;
        } else if (max === g) {
            h = (b - r) / d + 2;
        } else {
            h = (r - g) / d + 4;
        }
        h *= 60;
        if (h < 0) {
            h += 360;
        }
    }
    return { h, s: max === 0 ? 0 : d / max, v: max };
}

function intQsDrawGrid(form) {
    const picker = form.querySelector(".js-int-qs-picker");
    const canvas = picker.querySelector(".js-int-qs-grid");
    const ctx = canvas.getContext("2d");
    const width = canvas.width;
    const height = canvas.height;
    const hue = Number(picker.dataset.hue) || 0;
    const horizontal = ctx.createLinearGradient(0, 0, width, 0);
    horizontal.addColorStop(0, "#ffffff");
    horizontal.addColorStop(1, intQsHsvToHex(hue, 1, 1));
    ctx.fillStyle = horizontal;
    ctx.fillRect(0, 0, width, height);
    const vertical = ctx.createLinearGradient(0, 0, 0, height);
    vertical.addColorStop(0, "rgba(0,0,0,0)");
    vertical.addColorStop(1, "#000000");
    ctx.fillStyle = vertical;
    ctx.fillRect(0, 0, width, height);
    const marker = picker.querySelector(".js-int-qs-marker");
    marker.style.left = `${(Number(picker.dataset.sat) || 0) * 100}%`;
    marker.style.top = `${(1 - (Number(picker.dataset.val) || 0)) * 100}%`;
}

function intQsRememberHsv(form, hex) {
    const hsv = intQsHexToHsv(hex);
    const picker = form.querySelector(".js-int-qs-picker");
    picker.dataset.hue = String(hsv.h);
    picker.dataset.sat = String(hsv.s);
    picker.dataset.val = String(hsv.v);
    picker.querySelector(".js-int-qs-hue").value = String(Math.round(hsv.h));
}

function intQsSetCustomHex(form, hex) {
    const input = form.querySelector(".js-int-qs-custom");
    input.value = hex.toUpperCase();
    const swatch = form.querySelector(".js-int-qs-custom-swatch");
    swatch.style.background = hex;
    swatch.dataset.hex = hex;
    form.querySelector(".js-int-qs-custom-pick").checked = true;
}

function intQsOpenPicker(form) {
    const picker = form.querySelector(".js-int-qs-picker");
    const input = form.querySelector(".js-int-qs-custom");
    const swatch = form.querySelector(".js-int-qs-custom-swatch");
    const hex = intQsHex(input.value) || intQsHex(swatch.dataset.hex) || "#1f7a4d";
    intQsRememberHsv(form, hex);
    intQsSetCustomHex(form, hex);
    picker.classList.remove("d-none");
    intQsDrawGrid(form);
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
    for (const toggle of form.querySelectorAll(".js-int-qs-show")) {
        for (const line of preview.querySelectorAll(`[data-int-show="${toggle.dataset.show}"]`)) {
            line.classList.toggle("d-none", !toggle.checked);
        }
    }
    intQsTrack(form);
}

// Quote Settings: the Save button shows whether anything is unsaved (blue Save Changes)
// or not (grey Saved with a check). Saving posts in the background and says so beside
// the button; leaving with unsaved changes asks first.
function intQsSnapshot(form) {
    const parts = [];
    for (const [key, value] of new FormData(form)) {
        if (key !== "csrf_token" && key !== "logo") {
            parts.push([key, value]);
        }
    }
    return JSON.stringify(parts);
}

function intQsDirty(form) {
    if (form.dataset.intClean === undefined) {
        return false;
    }
    const logo = form.querySelector(".js-int-qs-logo");
    return Boolean(logo && logo.files && logo.files.length) || intQsSnapshot(form) !== form.dataset.intClean;
}

function intQsSaveState(form, state) {
    const button = form.querySelector(".js-int-qs-save");
    if (!button) {
        return;
    }
    const label = button.querySelector(".js-int-qs-save-label");
    if (label) {
        label.textContent = { dirty: "Save Changes", saving: "Saving\u2026", saved: "Saved" }[state];
    }
    button.classList.toggle("is-saved", state === "saved");
    button.disabled = state !== "dirty";
}

function intQsStatus(form, text, kind) {
    const status = form.querySelector(".js-int-qs-status");
    if (!status) {
        return;
    }
    status.textContent = text || "";
    status.classList.toggle("is-ok", kind === "ok");
    status.classList.toggle("is-error", kind === "error");
}

function intQsTrack(form) {
    if (form.dataset.intClean === undefined || form.dataset.intSaving === "1") {
        return;
    }
    const dirty = intQsDirty(form);
    intQsSaveState(form, dirty ? "dirty" : "saved");
    if (dirty && form.querySelector(".js-int-qs-status.is-ok")) {
        intQsStatus(form, "");
    }
}

function intQsSave(form) {
    const sent = intQsSnapshot(form);
    form.dataset.intSaving = "1";
    intQsSaveState(form, "saving");
    intQsStatus(form, "");
    return fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        credentials: "same-origin",
    }).then((response) => {
        const url = new URL(response.url, window.location.href);
        const error = url.searchParams.get("int_error");
        if (error) {
            throw new Error(error);
        }
        if (!response.ok || !url.searchParams.has("saved")) {
            throw new Error("Couldn't save your settings. Check your connection and try again.");
        }
        const logo = form.querySelector(".js-int-qs-logo");
        if (logo) {
            logo.value = "";
        }
        const name = form.querySelector(".js-int-qs-logo-name");
        if (name) {
            name.textContent = "";
        }
        form.dataset.intClean = sent;
        form.dataset.intSaving = "";
        intQsTrack(form);
        intQsStatus(form, "Quote settings saved.", "ok");
    }).catch((error) => {
        form.dataset.intSaving = "";
        intQsSaveState(form, "dirty");
        intQsStatus(form, error.message || "Couldn't save your settings.", "error");
        throw error;
    });
}

document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-int-qs-form");
    if (!form || form.dataset.intClean === undefined) {
        return;
    }
    ev.preventDefault();
    intQsSave(form).catch(() => {
        // Shown beside the button.
    });
});

let intQsLeaveGo = null;

document.addEventListener("click", (ev) => {
    if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) {
        return;
    }
    const link = ev.target.closest("a[href]");
    const form = document.querySelector(".js-int-qs-form");
    const dialog = document.querySelector(".js-int-qs-leave");
    if (!link || !form || !dialog || typeof dialog.showModal !== "function" || !intQsDirty(form)) {
        return;
    }
    const href = link.getAttribute("href") || "";
    if (link.target === "_blank" || link.hasAttribute("download") || !href || href.startsWith("#")
        || href.startsWith("mailto:") || href.startsWith("tel:") || href.startsWith("javascript:")) {
        return;
    }
    ev.preventDefault();
    intQsLeaveGo = () => window.location.assign(link.href);
    dialog.showModal();
});

document.addEventListener("click", (ev) => {
    const button = ev.target.closest(".js-int-qs-leave-stay, .js-int-qs-leave-discard, .js-int-qs-leave-save");
    if (!button) {
        return;
    }
    const dialog = button.closest(".js-int-qs-leave");
    const form = document.querySelector(".js-int-qs-form");
    const go = intQsLeaveGo;
    intQsLeaveGo = null;
    if (dialog && dialog.open) {
        dialog.close();
    }
    if (!form || !go || button.classList.contains("js-int-qs-leave-stay")) {
        return;
    }
    if (button.classList.contains("js-int-qs-leave-discard")) {
        form.dataset.intLeaving = "1";
        go();
        return;
    }
    intQsSave(form).then(go, () => {
        // Stay on the page; the error is beside the button.
    });
});

window.addEventListener("beforeunload", (ev) => {
    const form = document.querySelector(".js-int-qs-form");
    if (form && form.dataset.intLeaving !== "1" && intQsDirty(form)) {
        ev.preventDefault();
        ev.returnValue = "";
    }
});

function intQsBoot() {
    const form = document.querySelector(".js-int-qs-form");
    if (!form) {
        return;
    }
    form.dataset.intClean = intQsSnapshot(form);
    intQsTrack(form);
    // A save that came back through the page (no JavaScript path) shows its note once.
    const url = new URL(window.location.href);
    if (url.searchParams.has("saved")) {
        url.searchParams.delete("saved");
        history.replaceState(history.state, "", url.pathname + url.search + url.hash);
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", intQsBoot);
} else {
    intQsBoot();
}

document.addEventListener("focusin", (ev) => {
    if (!ev.target.classList.contains("js-int-qs-discount")) {
        return;
    }
    const form = ev.target.closest(".js-int-qs-form");
    const radio = form && form.querySelector("#int_basis_discount");
    if (radio && !radio.checked) {
        radio.checked = true;
    }
});

document.addEventListener("input", (ev) => {
    const form = ev.target.closest(".js-int-qs-form");
    if (!form) {
        return;
    }
    if (ev.target.classList.contains("js-int-qs-hue")) {
        const picker = form.querySelector(".js-int-qs-picker");
        picker.dataset.hue = ev.target.value;
        intQsSetCustomHex(form, intQsHsvToHex(ev.target.value, picker.dataset.sat, picker.dataset.val));
        intQsDrawGrid(form);
    } else if (ev.target.classList.contains("js-int-qs-custom")) {
        form.querySelector(".js-int-qs-custom-pick").checked = true;
        const hex = intQsHex(ev.target.value);
        const swatch = form.querySelector(".js-int-qs-custom-swatch");
        if (hex && swatch) {
            swatch.style.background = hex;
            swatch.dataset.hex = hex;
            intQsRememberHsv(form, hex);
            intQsDrawGrid(form);
        }
    }
    intQsRefresh(form);
});

document.addEventListener("click", (ev) => {
    const custom = ev.target.closest(".o_int_qs_custom");
    if (custom) {
        const form = custom.closest(".js-int-qs-form");
        if (form) {
            intQsOpenPicker(form);
            intQsRefresh(form);
        }
        return;
    }
    if (!ev.target.closest(".js-int-qs-picker")) {
        for (const picker of document.querySelectorAll(".js-int-qs-picker")) {
            picker.classList.add("d-none");
        }
    }
});

document.addEventListener("pointerdown", (ev) => {
    const canvas = ev.target.closest(".js-int-qs-grid");
    if (!canvas) {
        return;
    }
    const form = canvas.closest(".js-int-qs-form");
    const picker = form.querySelector(".js-int-qs-picker");
    canvas.setPointerCapture(ev.pointerId);
    const move = (point) => {
        const rect = canvas.getBoundingClientRect();
        const x = Math.min(Math.max(point.clientX - rect.left, 0), rect.width);
        const y = Math.min(Math.max(point.clientY - rect.top, 0), rect.height);
        picker.dataset.sat = String(rect.width ? x / rect.width : 0);
        picker.dataset.val = String(rect.height ? 1 - y / rect.height : 0);
        intQsSetCustomHex(form, intQsHsvToHex(picker.dataset.hue, picker.dataset.sat, picker.dataset.val));
        intQsDrawGrid(form);
        intQsRefresh(form);
    };
    move(ev);
    const stop = () => {
        canvas.removeEventListener("pointermove", move);
        canvas.removeEventListener("pointerup", stop);
    };
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("pointerup", stop);
});

document.addEventListener("change", (ev) => {
    const form = ev.target.closest(".js-int-qs-form");
    if (!form) {
        return;
    }
    if (ev.target.classList.contains("js-int-qs-logo")) {
        const file = ev.target.files && ev.target.files[0];
        const img = form.parentElement.querySelector(".js-int-qs-preview-logo");
        if (file && /^image\/(png|jpeg|webp)$/.test(file.type)) {
            const url = URL.createObjectURL(file);
            const thumb = form.querySelector(".js-int-qs-logo-thumb");
            for (const el of [img, thumb]) {
                if (el) {
                    el.src = url;
                    el.classList.remove("d-none");
                }
            }
            const empty = form.querySelector(".js-int-qs-logo-empty");
            if (empty) {
                empty.classList.add("d-none");
            }
        }
        const name = form.querySelector(".js-int-qs-logo-name");
        if (name) {
            name.textContent = file ? file.name : "";
        }
    }
    intQsRefresh(form);
});

// Keep the page where it was after Add, and reopen the fee panel after Add to Quote.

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

function intQuoteShowError(form, message) {
    let alert = form.parentElement.querySelector(".js-int-quote-error");
    if (!message) {
        if (alert) {
            alert.remove();
        }
        return;
    }
    if (!alert) {
        alert = document.createElement("div");
        alert.className = "alert alert-warning js-int-quote-error";
        alert.setAttribute("role", "alert");
        form.before(alert);
    }
    alert.textContent = message;
}

// Adding a product or a charge posts only that line, so the rest of the editor stays
// unsaved. The new line is stored so it has an id for its fields; if the dealer leaves
// with Don't save, lines added since the last save are removed again.
function intQuoteLineBody(form) {
    const body = new FormData();
    const csrf = form.querySelector('input[name="csrf_token"]');
    if (csrf) {
        body.set("csrf_token", csrf.value);
    }
    return body;
}

function intQuoteTrackAdded(form, lineId) {
    if (!lineId) {
        return;
    }
    const ids = (form.dataset.added || "").split(",").filter(Boolean);
    ids.push(String(lineId));
    form.dataset.added = ids.join(",");
}

function intQuoteDropAdded(form) {
    const ids = (form.dataset.added || "").split(",").filter(Boolean);
    form.dataset.added = "";
    if (!ids.length) {
        return;
    }
    const body = intQuoteLineBody(form);
    for (const id of ids) {
        body.set(`remove_${id}`, "1");
    }
    fetch(form.action, {
        method: "POST",
        body,
        credentials: "same-origin",
        keepalive: true,
        headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" },
    }).catch(() => {});
}

function intQuoteAddProduct(form, productId) {
    if (!productId) {
        return;
    }
    const search = form.querySelector(".js-int-quote-search");
    intQuoteHideResults();
    if (search) {
        search.value = "";
    }
    // Already on the quote: one more of it, on the page only.
    const existing = form.querySelector(`.js-int-quote-line[data-product-id="${productId}"]`);
    if (existing) {
        const qty = existing.querySelector(".js-int-quote-qty");
        const remove = existing.querySelector(".js-int-fav-remove-input");
        if (remove && remove.value === "1") {
            remove.value = "0";
            existing.classList.remove("d-none", "o_int_fav_removed");
            if (qty) {
                qty.value = "1";
            }
        } else if (qty) {
            qty.value = String((Number(qty.value) || 0) + 1);
        }
        intQuoteRecompute(form);
        intQuoteDirty(form);
        existing.scrollIntoView({ block: "nearest" });
        return;
    }
    intQuoteEnqueue(() => {
        const body = intQuoteLineBody(form);
        body.set("add_product", "1");
        body.set("product_id", String(productId));
        return intQuotePost(form, body);
    }).then((data) => {
        const lines = form.querySelector(".js-int-quote-lines");
        if (!lines || !data.line_html) {
            return;
        }
        lines.insertAdjacentHTML("beforeend", data.line_html);
        lines.classList.remove("d-none");
        intQuoteTrackAdded(form, data.line_id);
        const empty = form.querySelector(".js-int-quote-empty");
        if (empty) {
            empty.remove();
        }
        // The server priced it at the saved basis; follow the basis on the page.
        intQuoteApplyBasis(form);
        intQuoteDirty(form);
        const added = lines.lastElementChild;
        if (added) {
            added.scrollIntoView({ block: "nearest" });
        }
    }).catch((error) => {
        intQuoteShowError(form, error.message || "Could not add that product.");
    });
}

function intQuoteAddFee(form) {
    const button = form.querySelector(".js-int-quote-fee-add");
    window.clearTimeout(intQuoteSaveTimer);
    if (button) {
        button.disabled = true;
    }
    intQuoteEnqueue(() => {
        const body = intQuoteLineBody(form);
        body.set("intent", "custom");
        for (const key of ["custom_description", "custom_quantity", "custom_price", "custom_taxable", "custom_tax_percent"]) {
            const field = form.querySelector(`[name="${key}"]`);
            if (field && !field.disabled) {
                body.set(key, field.value);
            }
        }
        return intQuotePost(form, body);
    }).then((data) => {
        let section = form.querySelector("#int-quote-fees");
        if (!section) {
            section = document.createElement("div");
            section.id = "int-quote-fees";
            section.className = "o_int_quote_fees";
            section.innerHTML = '<h4>Labor and other charges</h4><div class="o_int_quote_lines"></div>';
            form.querySelector(".js-int-quote-fees").before(section);
        }
        section.querySelector(".o_int_quote_lines").insertAdjacentHTML("beforeend", data.line_html);
        intQuoteTrackAdded(form, data.line_id);
        const empty = form.querySelector(".js-int-quote-empty");
        if (empty) {
            empty.remove();
        }
        const description = form.querySelector(".js-int-quote-custom");
        const qty = form.querySelector("#int_quote_custom_qty");
        const price = form.querySelector("#int_quote_custom_price");
        const flag = form.querySelector(".js-int-quote-fees .js-int-quote-tax-flag");
        const rate = form.querySelector(".js-int-quote-fees .js-int-quote-tax-rate");
        const taxable = form.querySelector(".js-int-quote-fees .js-int-quote-taxable");
        if (description) {
            description.value = "";
        }
        if (qty) {
            qty.value = "1";
        }
        if (price) {
            price.value = "0";
        }
        if (flag) {
            flag.value = "0";
        }
        if (rate) {
            rate.value = "0";
            rate.disabled = true;
        }
        if (taxable) {
            taxable.setAttribute("aria-pressed", "false");
        }
        intQuoteRecompute(form);
        intQuoteDirty(form);
    }).catch((error) => {
        intQuoteShowError(form, error.message || "Could not add that charge.");
    }).finally(() => {
        const details = form.querySelector(".js-int-quote-fees");
        if (button && details && details.open) {
            button.disabled = false;
        }
    });
}

let intQuoteSaveTimer = 0;
let intQuoteSaveChain = Promise.resolve();

function intQuoteShouldSave(target) {
    if (target.closest(".js-int-quote-search")) {
        return false;
    }
    // The "add a charge" draft is stored by its own Add button, not by Save.
    if (target.closest(".js-int-quote-fees") && !target.closest(".js-int-quote-line")) {
        return false;
    }
    return true;
}

function intQuotePost(form, body) {
    return fetch(form.action, {
        method: "POST",
        body,
        credentials: "same-origin",
        headers: {
            "X-Requested-With": "XMLHttpRequest",
            Accept: "application/json",
        },
    }).then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || "Could not update the quote.");
        }
        intQuoteShowError(form, "");
        return data;
    });
}

function intQuoteEnqueue(job) {
    const run = intQuoteSaveChain.then(job, job);
    intQuoteSaveChain = run.then(() => {}, () => {});
    return run;
}

function intQuoteSaveBody(form) {
    const body = new FormData(form);
    for (const key of [
        "add_product", "product_id", "intent", "custom_description",
        "custom_quantity", "custom_price", "custom_taxable", "custom_tax_percent",
    ]) {
        body.delete(key);
    }
    return body;
}

function intQuoteSaveNow(form) {
    window.clearTimeout(intQuoteSaveTimer);
    const started = form.dataset.dirtyAt || "";
    if (form.dataset.dirty === "1") {
        intQuoteSaveState(form, "saving");
    }
    return intQuoteEnqueue(() => intQuotePost(form, intQuoteSaveBody(form))).then((data) => {
        if ((form.dataset.dirtyAt || "") === started) {
            intQuoteMarkClean(form);
        } else {
            intQuoteSaveState(form, "dirty");
        }
        return data;
    }, (error) => {
        if (form.dataset.dirty === "1") {
            intQuoteSaveState(form, "dirty");
        }
        throw error;
    });
}

function intQuoteDisarm(form) {
    if (form.dataset.armed !== "1" || form.dataset.dirty === "1") {
        return;
    }
    form.dataset.armed = "";
    form.dataset.ignorePop = "1";
    history.back();
}

function intQuoteSendCart(mode) {
    const cartForm = document.querySelector(".js-int-quote-cart-form");
    if (!cartForm) {
        return;
    }
    const input = cartForm.querySelector(".js-int-quote-cart-mode");
    if (input) {
        input.value = mode;
    }
    const form = document.querySelector(".js-int-quote-edit");
    if (form) {
        intQuoteMarkClean(form);
    }
    cartForm.submit();
}

let intQuoteLeaveGo = null;

function intQuoteAskLeave(form, go) {
    const dialog = document.querySelector(".js-int-quote-leave");
    intQuoteLeaveGo = go;
    if (dialog && typeof dialog.showModal === "function") {
        if (!dialog.open) {
            dialog.showModal();
        }
        return;
    }
    intQuoteSaveNow(form).then(() => {
        intQuoteMarkClean(form);
        go();
    }).catch((error) => {
        intQuoteShowError(form, error.message || "Could not update the quote.");
    });
}

document.addEventListener("click", (ev) => {
    const link = ev.target.closest(".js-int-quote-pdf");
    if (!link) {
        return;
    }
    const form = link.closest(".js-int-quote-edit");
    if (!form || link.dataset.intBusy === "1") {
        return;
    }
    ev.preventDefault();
    // Open during the click so the new tab is not blocked after the save returns.
    const tab = window.open("about:blank", "_blank");
    link.dataset.intBusy = "1";
    intQuoteSaveNow(form).then(() => {
        if (tab) {
            tab.location.href = link.href;
        } else {
            window.location.assign(link.href);
        }
    }).catch((error) => {
        if (tab) {
            tab.close();
        }
        intQuoteShowError(form, error.message || "Could not update the quote.");
    }).finally(() => {
        delete link.dataset.intBusy;
    });
});

document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    ev.preventDefault();
    const submitter = ev.submitter;
    if (submitter && submitter.name === "intent" && submitter.value === "custom") {
        intQuoteAddFee(form);
        return;
    }
    intQuoteSaveNow(form).then(() => {
        const note = form.querySelector(".js-int-quote-saved");
        if (note && form.dataset.dirty !== "1") {
            note.textContent = "Saved";
        }
        intQuoteDisarm(form);
    }).catch((error) => {
        intQuoteShowError(form, error.message || "Could not update the quote.");
    });
});

document.addEventListener("click", (ev) => {
    const button = ev.target.closest(".js-int-quote-leave-save, .js-int-quote-leave-discard, .js-int-quote-leave-stay");
    if (!button) {
        return;
    }
    const dialog = document.querySelector(".js-int-quote-leave");
    const form = document.querySelector(".js-int-quote-edit");
    if (button.classList.contains("js-int-quote-leave-stay")) {
        intQuoteLeaveGo = null;
        if (dialog && dialog.open) {
            dialog.close();
        }
        return;
    }
    const go = intQuoteLeaveGo;
    intQuoteLeaveGo = null;
    if (dialog && dialog.open) {
        dialog.close();
    }
    if (!form) {
        return;
    }
    if (button.classList.contains("js-int-quote-leave-discard")) {
        intQuoteDropAdded(form);
        intQuoteMarkClean(form);
        if (go) {
            go();
        }
        return;
    }
    intQuoteSaveNow(form).then(() => {
        if (go) {
            go();
        }
    }).catch((error) => {
        intQuoteShowError(form, error.message || "Could not update the quote.");
    });
});

document.addEventListener("click", (ev) => {
    if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) {
        return;
    }
    const link = ev.target.closest("a[href]");
    const form = document.querySelector(".js-int-quote-edit");
    if (!link || !form || form.dataset.dirty !== "1") {
        return;
    }
    if (link.classList.contains("js-int-quote-pdf") || link.target === "_blank" || link.hasAttribute("download")) {
        return;
    }
    const href = link.getAttribute("href") || "";
    if (!href || href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:") || href.startsWith("javascript:")) {
        return;
    }
    ev.preventDefault();
    intQuoteAskLeave(form, () => {
        window.location.assign(link.href);
    });
});

window.addEventListener("popstate", () => {
    const form = document.querySelector(".js-int-quote-edit");
    if (!form) {
        return;
    }
    if (form.dataset.ignorePop === "1") {
        form.dataset.ignorePop = "";
        return;
    }
    if (form.dataset.dirty !== "1") {
        return;
    }
    history.pushState({ intQuoteGuard: 1 }, "");
    form.dataset.armed = "1";
    intQuoteAskLeave(form, () => {
        intQuoteMarkClean(form);
        form.dataset.armed = "";
        form.dataset.ignorePop = "1";
        history.go(-2);
    });
});

window.addEventListener("beforeunload", (ev) => {
    const form = document.querySelector(".js-int-quote-edit");
    if (form && form.dataset.dirty === "1") {
        ev.preventDefault();
        ev.returnValue = "";
    }
});

document.addEventListener("click", (ev) => {
    const button = ev.target.closest(".js-int-quote-cart, .js-int-quote-cart-replace, .js-int-quote-cart-combine, .js-int-quote-cart-cancel");
    if (!button) {
        return;
    }
    const dialog = document.querySelector(".js-int-quote-cart-dialog");
    if (button.classList.contains("js-int-quote-cart-cancel")) {
        if (dialog && dialog.open) {
            dialog.close();
        }
        return;
    }
    if (button.classList.contains("js-int-quote-cart-replace")) {
        if (dialog && dialog.open) {
            dialog.close();
        }
        intQuoteSendCart("replace");
        return;
    }
    if (button.classList.contains("js-int-quote-cart-combine")) {
        if (dialog && dialog.open) {
            dialog.close();
        }
        intQuoteSendCart("combine");
        return;
    }
    const form = button.closest(".js-int-quote-edit");
    if (!form) {
        return;
    }
    const openCart = () => {
        const count = Number(form.dataset.cartCount || 0);
        if (count > 0 && dialog && typeof dialog.showModal === "function") {
            dialog.showModal();
            return;
        }
        intQuoteSendCart("combine");
    };
    if (form.dataset.dirty === "1") {
        intQuoteSaveNow(form).then(openCart).catch((error) => {
            intQuoteShowError(form, error.message || "Could not update the quote.");
        });
        return;
    }
    openCart();
});

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", intQuoteOpenCartChoice);
} else {
    intQuoteOpenCartChoice();
}

function intQuoteOpenCartChoice() {
    const form = document.querySelector(".js-int-quote-edit");
    if (!form || form.dataset.cartChoice !== "1") {
        return;
    }
    const dialog = document.querySelector(".js-int-quote-cart-dialog");
    if (dialog && typeof dialog.showModal === "function" && !dialog.open) {
        dialog.showModal();
    }
}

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

// First-visit Quote User Guide. Without JavaScript every step and Got it / Skip still show.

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
        const card = document.querySelector(".o_int_quote .js-int-quote-tutorial");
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

// Customer Quotes list: Delete asks in the site's own dialog instead of the browser's confirm().
let intQuoteDeleteForm = null;

document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-int-quote-delete-form");
    if (!form) {
        return;
    }
    const dialog = document.querySelector(".js-int-quote-delete-dialog");
    ev.preventDefault();
    if (!dialog || typeof dialog.showModal !== "function") {
        if (window.confirm("Delete this quote?")) {
            form.submit();
        }
        return;
    }
    intQuoteDeleteForm = form;
    const label = dialog.querySelector(".js-int-quote-delete-label");
    if (label) {
        label.textContent = form.dataset.quoteLabel || "This quote";
    }
    dialog.showModal();
    dialog.querySelector(".js-int-quote-delete-cancel")?.focus();
});

document.addEventListener("click", (ev) => {
    const button = ev.target.closest(".js-int-quote-delete-cancel, .js-int-quote-delete-confirm");
    if (!button) {
        return;
    }
    const dialog = button.closest(".js-int-quote-delete-dialog");
    const form = intQuoteDeleteForm;
    dialog?.close();
    intQuoteDeleteForm = null;
    if (form && button.classList.contains("js-int-quote-delete-confirm")) {
        button.disabled = true;
        form.submit();
    }
});
