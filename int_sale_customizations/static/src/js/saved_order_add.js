// Add to Saved Order (SPEC decision 73): the dialog opened from a shop card or the product
// page. It fills in the product, then saves through /shop/int_saved_order/add and shows
// "Added to … · View". The quantity − and + come from favorites.js.

function intSavedEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) {
        el.className = className;
    }
    if (text !== undefined) {
        el.textContent = text;
    }
    return el;
}

function intSavedShowNewName(form) {
    const picked = form.querySelector("input[name='favorite_id']:checked");
    const row = form.querySelector(".js-int-saved-add-new-row");
    const isNew = !picked || picked.value === "new";
    row.classList.toggle("d-none", !isNew);
    return isNew;
}

function intSavedError(form, message) {
    const box = form.querySelector(".js-int-saved-add-error");
    box.textContent = message || "";
    box.classList.toggle("d-none", !message);
}

// The product page saves the variant chosen there; Odoo keeps it in the form's product_id.
function intSavedVariantOnPage(button) {
    const form = button.closest("form");
    const input = form && form.querySelector("input[name='product_id']");
    return (input && input.value) || button.dataset.intProduct;
}

document.addEventListener("show.bs.modal", (ev) => {
    if (ev.target.id !== "int_saved_add_modal") {
        return;
    }
    const button = ev.relatedTarget;
    const form = ev.target.querySelector(".js-int-saved-add-form");
    if (!button || !form) {
        return;
    }
    const productId = button.dataset.intPage ? intSavedVariantOnPage(button) : button.dataset.intProduct;
    form.querySelector("input[name='product_id']").value = productId || "";
    form.querySelector(".js-int-saved-add-name").textContent = button.dataset.intName || "";
    form.querySelector("input[name='quantity']").value = "1";
    intSavedError(form, "");

    // Several variants on a shop card: choose one in the dialog.
    const variantRow = form.querySelector(".js-int-saved-add-variant-row");
    const select = form.querySelector(".js-int-saved-add-variant");
    select.replaceChildren();
    let variants = [];
    try {
        variants = JSON.parse(button.dataset.intVariants || "[]");
    } catch {
        variants = [];
    }
    for (const [id, name] of variants) {
        const option = intSavedEl("option", "", name);
        option.value = String(id);
        option.selected = String(id) === String(productId);
        select.append(option);
    }
    variantRow.classList.toggle("d-none", variants.length < 2);
    intSavedShowNewName(form);
});

document.addEventListener("change", (ev) => {
    const form = ev.target.closest(".js-int-saved-add-form");
    if (!form) {
        return;
    }
    if (ev.target.name === "favorite_id" && intSavedShowNewName(form)) {
        form.querySelector("input[name='name']").focus();
    }
    if (ev.target.classList.contains("js-int-saved-add-variant")) {
        form.querySelector("input[name='product_id']").value = ev.target.value;
    }
});

function intSavedToast(result) {
    document.querySelector(".o_int_saved_toast")?.remove();
    const toast = intSavedEl("div", "o_int_saved_toast");
    toast.setAttribute("role", "status");
    toast.append(intSavedEl("i", "fa fa-bookmark"));
    toast.firstChild.setAttribute("aria-hidden", "true");
    toast.append(intSavedEl("span", "", `Added to “${result.name}”.`));
    const link = intSavedEl("a", "", "View");
    link.href = result.url;
    toast.append(link);
    document.body.append(toast);
    setTimeout(() => toast.remove(), 6000);
}

// Keep the dialog's list current, so a second add on the same page sees a new saved order.
function intSavedUpdateChoice(form, result) {
    const choices = form.querySelector(".js-int-saved-add-choices");
    let input = choices.querySelector(`input[name='favorite_id'][value='${result.id}']`);
    if (!input) {
        const label = intSavedEl("label", "o_int_saved_add_choice");
        input = intSavedEl("input", "form-check-input");
        input.type = "radio";
        input.name = "favorite_id";
        input.value = String(result.id);
        label.append(input, intSavedEl("span", "o_int_saved_add_choice_name", result.name),
            intSavedEl("span", "o_int_saved_add_choice_count", ""));
        choices.prepend(label);
    }
    input.closest("label").querySelector(".o_int_saved_add_choice_count").textContent = result.count_label;
    input.checked = true;
    form.querySelector("input[name='name']").value = "";
    intSavedShowNewName(form);
}

document.addEventListener("submit", async (ev) => {
    const form = ev.target.closest(".js-int-saved-add-form");
    if (!form) {
        return;
    }
    ev.preventDefault();
    const submit = form.querySelector(".js-int-saved-add-submit");
    const isNew = intSavedShowNewName(form);
    const picked = form.querySelector("input[name='favorite_id']:checked");
    const name = form.querySelector("input[name='name']").value.trim();
    if (isNew && !name) {
        intSavedError(form, "Name the new saved order.");
        form.querySelector("input[name='name']").focus();
        return;
    }
    const params = {
        product_id: form.querySelector("input[name='product_id']").value,
        quantity: form.querySelector("input[name='quantity']").value,
        favorite_id: isNew ? "new" : picked.value,
        name: isNew ? name : "",
    };
    submit.disabled = true;
    intSavedError(form, "");
    try {
        const response = await fetch("/shop/int_saved_order/add", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: Date.now(), params }),
        });
        const data = await response.json();
        const result = data.result || {};
        if (data.error || result.error) {
            intSavedError(form, result.error || "That didn't save. Try again.");
            return;
        }
        intSavedUpdateChoice(form, result);
        form.querySelector("[data-bs-dismiss='modal']").click();
        intSavedToast(result);
    } catch {
        intSavedError(form, "That didn't save. Check your connection and try again.");
    } finally {
        submit.disabled = false;
    }
});
