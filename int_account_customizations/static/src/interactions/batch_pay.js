import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Invoice list: tick open invoices, see the total on Pay Selected, and send the ticked ids.
// The ticks sit in the table and belong to the form through their form="int_batch_pay_form".
export class InvoiceBatchPay extends Interaction {
    static selector = "#int_batch_pay_form";
    dynamicContent = {
        _root: { "t-on-submit": this.onSubmit },
        _document: {
            "t-on-change": this.onChange,
        },
    };

    start() {
        this.button = this.el.querySelector(".o_int_batch_pay_button");
        this.total = this.el.querySelector(".o_int_batch_pay_total");
        this.refresh();
    }

    get checks() {
        return [...document.querySelectorAll(".o_int_batch_pay_check")];
    }

    onChange(ev) {
        const target = ev.target;
        if (target.classList?.contains("o_int_batch_pay_all")) {
            for (const check of this.checks) {
                check.checked = target.checked;
            }
        } else if (!target.classList?.contains("o_int_batch_pay_check")) {
            return;
        }
        this.refresh();
    }

    onSubmit(ev) {
        if (!this.checks.some((check) => check.checked)) {
            ev.preventDefault();
        }
    }

    refresh() {
        const checks = this.checks;
        const ticked = checks.filter((check) => check.checked);
        const sum = ticked.reduce((total, check) => total + parseFloat(check.dataset.amount || 0), 0);
        this.button.disabled = !ticked.length;
        this.total.textContent = ticked.length ? ` (${this.format(sum, ticked[0])})` : "";
        const all = document.querySelector(".o_int_batch_pay_all");
        if (all) {
            all.checked = ticked.length > 0 && ticked.length === checks.length;
            all.indeterminate = ticked.length > 0 && ticked.length < checks.length;
        }
    }

    format(amount, check) {
        const number = amount.toLocaleString(document.documentElement.lang || undefined, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
        const symbol = check.dataset.currencySymbol || "";
        return check.dataset.currencyPosition === "after" ? `${number} ${symbol}` : `${symbol}${number}`;
    }
}

registry.category("public.interactions").add("int_account_customizations.invoice_batch_pay", InvoiceBatchPay);
