from odoo.http import Controller, request, route

from odoo.addons.website_sale_wishlist.controllers.main import WebsiteSaleWishlist


class IntWishlistToggle(Controller):
    """The wishlist heart toggles: a second click removes the product (SPEC decision 69).

    Odoo's own remove route takes a wishlist line id, which the shop cards don't carry.
    This removes by product, and only from the visitor's own wishlist: the partner's
    lines when signed in, the lines saved in this session when signed out.
    """

    @route("/shop/wishlist/int_remove_product", type="jsonrpc", auth="public", website=True)
    def int_wishlist_remove_product(self, product_id=None, product_template_id=None, **kwargs):
        """Remove a variant (product page) or every variant of a template (shop card,
        whose heart stands for the template). Returns the product ids removed."""
        product_id = self._int_positive_int(product_id)
        template_id = self._int_positive_int(product_template_id)
        if product_id:
            product_domain = [("product_id", "=", product_id)]
        elif template_id:
            product_domain = [("product_id.product_tmpl_id", "=", template_id)]
        else:
            return []
        Wishlist = request.env["product.wishlist"]
        if request.website.is_public_user():
            session_ids = [
                wish_id for wish_id in request.session.get("wishlist_ids") or [] if isinstance(wish_id, int)
            ]
            # Ownership comes from the session ids, fixed before sudo.
            wishes = Wishlist.sudo().search([("id", "in", session_ids)] + product_domain)
            if wishes:
                request.session["wishlist_ids"] = [wish_id for wish_id in session_ids if wish_id not in wishes.ids]
        else:
            wishes = Wishlist.search([
                ("partner_id", "=", request.env.user.partner_id.id),
                ("website_id", "=", request.website.id),
            ] + product_domain)
        removed = wishes.product_id.ids
        wishes.unlink()
        return removed

    @staticmethod
    def _int_positive_int(value):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return 0
        return value if value > 0 else 0


class IntWishlistPage(WebsiteSaleWishlist):
    """Dealers have no wishlist (SPEC decision 73): the page sends them to Saved Orders."""

    @route()
    def get_wishlist(self, **kw):
        if request.website._int_is_dealer_visitor():
            return request.redirect("/my/favorites")
        return super().get_wishlist(**kw)
