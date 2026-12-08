// Request an Address Change (SPEC decision 75): the State list follows the Country, from
// Odoo's own /my/address/country_info route (the same one the address form uses).
document.addEventListener("change", async (ev) => {
    const country = ev.target.closest(".js-int-addr-country");
    if (!country) {
        return;
    }
    const state = country.form?.querySelector(".js-int-addr-state");
    if (!state) {
        return;
    }
    let states = [];
    try {
        const response = await fetch(`/my/address/country_info/${encodeURIComponent(country.value)}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: Date.now(), params: { address_type: "billing" } }),
        });
        const data = await response.json();
        states = data.result?.states || [];
    } catch {
        states = [];
    }
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = "State";
    const options = states
        .map(([id, name]) => {
            const option = document.createElement("option");
            option.value = String(id);
            option.textContent = name;
            return option;
        })
        .sort((a, b) => a.textContent.localeCompare(b.textContent));
    state.replaceChildren(blank, ...options);
    state.value = "";
});
