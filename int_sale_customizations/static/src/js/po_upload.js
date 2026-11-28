// Add a product to a purchase-order review. The search result has no price.
// Clicking it posts the product id; the server adds the line.

function intPoText(tag, className, text) {
    const el = document.createElement(tag);
    if (className) {
        el.className = className;
    }
    el.textContent = text;
    return el;
}

function intPoShowResults(form, products) {
    const list = form.querySelector(".js-int-po-results");
    list.replaceChildren();
    if (!products.length) {
        list.appendChild(intPoText("li", "o_int_fav_noresult", "No products found."));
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
        label.appendChild(intPoText("span", "", product.name || ""));
        if (product.sku) {
            label.appendChild(intPoText("small", "", `SKU ${product.sku}`));
        }
        button.appendChild(label);
        button.appendChild(intPoText("span", "o_int_fav_result_add", "Add"));
        button.addEventListener("click", () => {
            if (!product.id) {
                return;
            }
            form.querySelector(".js-int-po-product").value = String(product.id);
            form.querySelector(".js-int-po-add").click();
        });
        item.appendChild(button);
        list.appendChild(item);
    }
    list.classList.remove("d-none");
}

let intPoTimer = 0;
let intPoSeq = 0;

document.addEventListener("input", (ev) => {
    const search = ev.target.closest(".js-int-po-search");
    if (!search) {
        return;
    }
    const form = search.closest(".js-int-po-edit");
    const term = search.value.trim();
    window.clearTimeout(intPoTimer);
    if (term.length < 2) {
        form.querySelector(".js-int-po-results").classList.add("d-none");
        return;
    }
    intPoTimer = window.setTimeout(async () => {
        const seq = ++intPoSeq;
        try {
            const response = await fetch(
                `/my/po-upload/products?q=${encodeURIComponent(term)}`,
                { credentials: "same-origin", headers: { Accept: "application/json" } },
            );
            const data = await response.json();
            if (seq === intPoSeq) {
                intPoShowResults(form, data.products || []);
            }
        } catch {
            // Leave the list as it was; the person can type again.
        }
    }, 250);
});

document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.closest(".js-int-po-search")) {
        ev.preventDefault();
    }
});
