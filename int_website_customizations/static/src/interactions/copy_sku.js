import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// SPEC decision 82: Copy next to the SKU on the product page.
export class CopySku extends Interaction {
    static selector = ".o_int_sku_copy";
    dynamicContent = {
        _root: { "t-on-click.noUpdate": this.onCopy },
    };

    async onCopy() {
        const sku = this.el.dataset.sku || "";
        try {
            await navigator.clipboard.writeText(sku);
        } catch {
            // Older browsers or no clipboard permission: select the text instead.
            const value = this.el.parentElement.querySelector(".o_int_sku_value");
            if (value) {
                const range = document.createRange();
                range.selectNodeContents(value);
                const selection = window.getSelection();
                selection.removeAllRanges();
                selection.addRange(range);
            }
            return;
        }
        const label = this.el.querySelector(".o_int_sku_copy_label");
        if (label) {
            label.textContent = "Copied";
            this.waitForTimeout(() => (label.textContent = "Copy"), 1500);
        }
    }
}

registry.category("public.interactions").add("int_website_customizations.copy_sku", CopySku);
