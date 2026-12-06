// Checkout Memo (SPEC decision 71): saves as the dealer types, and once more when the
// box loses focus, so it is on the order before any Pay or Place Order button is used.
// The Place Order on Account form also carries a copy of it.

const INT_MEMO_DELAY = 400;
let intMemoTimer = 0;
let intMemoSaved = null;

function intMemoCsrf() {
    return (typeof odoo !== "undefined" && odoo.csrf_token) || "";
}

function intMemoStatus(text) {
    for (const el of document.querySelectorAll(".js-int-checkout-memo-status")) {
        el.textContent = text;
    }
}

function intMemoSync(value) {
    for (const copy of document.querySelectorAll(".js-int-checkout-memo-copy")) {
        copy.value = value;
    }
}

function intMemoBody(value) {
    const body = new FormData();
    body.append("int_memo", value);
    body.append("csrf_token", intMemoCsrf());
    return body;
}

async function intMemoSave(box) {
    window.clearTimeout(intMemoTimer);
    const value = box.value;
    if (value === intMemoSaved) {
        return;
    }
    try {
        const response = await fetch("/shop/int_memo", {
            method: "POST",
            body: intMemoBody(value),
            credentials: "same-origin",
            headers: { Accept: "application/json" },
        });
        if (response.ok) {
            intMemoSaved = value;
            intMemoStatus("Saved");
        } else {
            intMemoStatus("Couldn't save the memo. Try again.");
        }
    } catch {
        intMemoStatus("Couldn't save the memo. Try again.");
    }
}

document.addEventListener("focusin", (ev) => {
    const box = ev.target.closest(".js-int-checkout-memo");
    if (box && intMemoSaved === null) {
        intMemoSaved = box.value;
    }
});

document.addEventListener("input", (ev) => {
    const box = ev.target.closest(".js-int-checkout-memo");
    if (!box) {
        return;
    }
    intMemoSync(box.value);
    intMemoStatus("");
    window.clearTimeout(intMemoTimer);
    intMemoTimer = window.setTimeout(() => intMemoSave(box), INT_MEMO_DELAY);
});

// Leaving the box (often to click Pay) saves right away. A beacon survives the page
// changing, which a plain request may not.
document.addEventListener("focusout", (ev) => {
    const box = ev.target.closest(".js-int-checkout-memo");
    if (!box || box.value === intMemoSaved) {
        return;
    }
    window.clearTimeout(intMemoTimer);
    if (navigator.sendBeacon && navigator.sendBeacon("/shop/int_memo", intMemoBody(box.value))) {
        intMemoSaved = box.value;
        return;
    }
    intMemoSave(box);
});
