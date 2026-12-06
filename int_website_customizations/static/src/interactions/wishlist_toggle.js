import { rpc } from "@web/core/network/rpc";
import { patch } from "@web/core/utils/patch";
import { AddProductToWishlistButton } from "@website_sale_wishlist/interactions/add_product_to_wishlist_button";
import { ProductDetail } from "@website_sale_wishlist/interactions/product_detail";
import wishlistUtils from "@website_sale_wishlist/js/website_sale_wishlist_utils";

// SPEC decision 69: the wishlist heart toggles on shop cards, product snippets and the
// product page. Odoo's heart only adds and then disables itself; a second click here
// removes the product. Cart lines' "Save for Later" (.js_delete_product) is left alone.

function intShowHeart(el, inWishlist) {
    wishlistUtils.updateDisabled(el, false);
    el.classList.toggle("o_in_wishlist", inWishlist);
    el.setAttribute("aria-pressed", inWishlist ? "true" : "false");
    el.setAttribute("title", inWishlist ? "Remove from wishlist" : "Add to wishlist");
    const icon = el.querySelector(".fa");
    if (icon) {
        icon.classList.toggle("fa-heart", inWishlist);
        icon.classList.toggle("fa-heart-o", !inWishlist);
    }
    // Shop cards carry a text label next to the heart.
    const label = el.querySelector(".o_label");
    if (label) {
        label.textContent = inWishlist ? "In your wishlist" : "Add to wishlist";
    }
}

function intIsToggleHeart(el) {
    return !el.classList.contains("js_delete_product");
}

patch(AddProductToWishlistButton.prototype, {
    async addProduct(ev) {
        const el = ev.currentTarget;
        if (!intIsToggleHeart(el)) {
            return super.addProduct(ev);
        }
        // A shop-card heart stands for the product (template); the product page's
        // heart follows the selected variant.
        const isCard = el.classList.contains("o_add_wishlist");
        const productId = parseInt(el.dataset.productProductId) || 0;
        const templateId = parseInt(el.dataset.productTemplateId) || 0;
        const inWishlist =
            el.classList.contains("o_in_wishlist") ||
            (productId > 0 && wishlistUtils.getWishlistProductIds().includes(productId));
        if (inWishlist) {
            const params = isCard || !productId
                ? { product_template_id: templateId }
                : { product_id: productId };
            const removed = await this.waitFor(rpc("/shop/wishlist/int_remove_product", params));
            for (const id of removed || []) {
                wishlistUtils.removeWishlistProduct(id);
            }
            wishlistUtils.updateWishlistNavBar();
            intShowHeart(el, false);
            return;
        }
        await super.addProduct(ev);
        // Odoo disables the heart once the product is added; that is the signal.
        intShowHeart(el, el.classList.contains("disabled") || el.disabled === true);
    },
});

patch(ProductDetail.prototype, {
    onChangeVariant(ev) {
        super.onChangeVariant(ev);
        const productId = parseInt(ev.target.value);
        const button = ev.target.closest(".js_product")?.querySelector("[data-action='o_wishlist']");
        if (button && intIsToggleHeart(button)) {
            intShowHeart(button, wishlistUtils.getWishlistProductIds().includes(productId));
        }
    },
});
