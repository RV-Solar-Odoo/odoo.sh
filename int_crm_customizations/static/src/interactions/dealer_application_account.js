import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

// On the dealer application (the only lead form with the State dropdown):
// - send it to /dealer-application/thank-you, which offers an account to anyone not signed in;
// - for visitors who aren't signed in, a box above the form to sign in first.
// Both are undone when the interaction stops, so the website editor never saves them.
const THANKS_PAGE = "/dealer-application/thank-you";

export class DealerApplicationAccount extends Interaction {
    static selector = ".s_website_form form[data-model_name='crm.lead']";

    start() {
        if (!this.el.querySelector("[name='int_state_id']")) {
            return;
        }
        const { successMode, successPage } = this.el.dataset;
        this.el.dataset.successMode = "redirect";
        this.el.dataset.successPage = THANKS_PAGE;
        this.registerCleanup(() => {
            this.restore("successMode", successMode);
            this.restore("successPage", successPage);
        });
        if (session.is_public) {
            this.insert(this.signInBox(), this.el, "beforebegin");
        }
    }

    restore(key, value) {
        if (value === undefined) {
            delete this.el.dataset[key];
        } else {
            this.el.dataset[key] = value;
        }
    }

    signInBox() {
        const box = document.createElement("div");
        box.className = "alert alert-info d-flex flex-wrap align-items-center gap-2 o_int_application_signin";
        const text = document.createElement("span");
        text.className = "me-auto";
        text.textContent = "Already have an account with us? Sign in first. New here? You can create one after you apply.";
        const link = document.createElement("a");
        link.className = "btn btn-sm btn-primary";
        link.href = `/web/login?redirect=${encodeURIComponent(window.location.pathname)}`;
        link.textContent = "Sign In";
        box.append(text, link);
        return box;
    }
}

registry
    .category("public.interactions")
    .add("int_crm_customizations.dealer_application_account", DealerApplicationAccount);
