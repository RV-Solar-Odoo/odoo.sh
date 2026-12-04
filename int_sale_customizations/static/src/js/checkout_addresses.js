// Checkout, dealers: the search box on each delivery address tab filters that tab's cards.
document.addEventListener("input", (ev) => {
    const input = ev.target.closest(".js-int-checkout-addr-search");
    if (!input) {
        return;
    }
    const pane = input.closest(".tab-pane");
    const term = input.value.trim().toLowerCase();
    let shown = 0;
    for (const card of pane.querySelectorAll(".o_address_card")) {
        const match = !term || card.textContent.toLowerCase().includes(term);
        card.classList.toggle("d-none", !match);
        if (match) {
            shown += 1;
        }
    }
    const none = pane.querySelector(".js-int-checkout-addr-nomatch");
    if (none) {
        none.classList.toggle("d-none", !term || shown > 0);
    }
});

document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.closest(".js-int-checkout-addr-search")) {
        ev.preventDefault();
    }
});

// Odoo updates only the first delivery Add Address link when "Same as delivery address" is
// toggled. With a tab each, keep both links in step.
document.addEventListener("change", (ev) => {
    if (ev.target.id !== "use_delivery_as_billing") {
        return;
    }
    for (const link of document.querySelectorAll(".o_int_checkout_addresses .o_address_card_add_new")) {
        const url = new URL(link.href);
        url.searchParams.set("use_delivery_as_billing", String(ev.target.checked));
        link.href = url.toString();
    }
});
