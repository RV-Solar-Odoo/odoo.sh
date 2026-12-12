import re
from urllib.parse import quote as url_quote

from odoo import _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request, route
from odoo.tools.image import image_data_uri
from odoo.tools.misc import formatLang

from odoo.addons.int_crm_customizations.models.dealer_certificate import MAX_LOGO_BYTES

from odoo.addons.sale.controllers.portal import CustomerPortal

from ..models.dealer_quote import int_pdf_with_title
from ..models.res_partner import QUOTE_ACCENTS, QUOTE_BASES, QUOTE_SHOW_OPTIONS, int_percent_text

# Keep this in step with CUSTOMER_PRICE_KEYS. Wholesale is not in the list.
PUBLIC_PRODUCT_KEYS = ("id", "name", "sku", "price", "msrp", "map_missing")

_QUOTE_NEXT = re.compile(r"^/my/customer-quotes(?:/[0-9]+)?$")


def _int_safe_quote_path(path):
    path = (path or "").strip()
    if not _QUOTE_NEXT.match(path):
        return "/my/customer-quotes"
    return path


def _int_redirect(path, error=None):
    if error:
        path = "%s?int_error=%s" % (path, url_quote(str(error)))
    return request.redirect(path)


class IntCustomerQuotePortal(CustomerPortal):
    """Quotes a dealer writes for their own customer. /my/quotes stays RV Solar's."""

    def _int_quote_company(self):
        return request.website.company_id or request.env.company

    def _int_quote_user(self):
        user = request.env.user
        if not user or user._is_public() or not user.int_portal_can("create_quotes"):
            return None
        return user

    def _int_quote_owner(self):
        """Portal owners set the company default. Staff use the contact form."""
        user = self._int_quote_user()
        if not user or not user.share or not user.int_portal_can("manage_users"):
            return None
        return user

    @route("/my/customer-quotes", type="http", auth="user", website=True, methods=["GET", "POST"], sitemap=False)
    def int_customer_quotes(self, **post):
        user = self._int_quote_user()
        if not user:
            return request.redirect("/my")
        company = self._int_quote_company()
        Quote = request.env["int.dealer.quote"]
        if request.httprequest.method == "POST":
            try:
                quote = Quote._int_create(
                    user, company, post.get("customer_name"),
                    email=post.get("customer_email"), phone=post.get("customer_phone"),
                    basis=post.get("price_basis"), discount=post.get("quote_discount"),
                )
            except (UserError, AccessError) as exc:
                return _int_redirect("/my/customer-quotes", exc.args[0])
            return request.redirect("/my/customer-quotes/%s" % quote.id)
        commercial = user.partner_id.commercial_partner_id
        basis = commercial.int_quote_price_basis if commercial.int_quote_price_basis in QUOTE_BASES else "map"
        return request.render("int_sale_customizations.portal_customer_quotes", {
            "page_name": "int_customer_quotes",
            "quotes": Quote._int_for_user(user, company),
            "int_basis": basis,
            "int_discount": int_percent_text(commercial.int_quote_discount),
            "int_can_set_basis": bool(self._int_quote_owner()),
            "int_quote_tab": "quotes",
            "int_show_tutorial": not user.int_quote_tutorial_done,
            "int_error": post.get("int_error") or "",
        })

    @route("/my/customer-quotes/tutorial", type="http", auth="user", website=True, methods=["GET", "POST"], sitemap=False)
    def int_customer_quote_tutorial(self, **post):
        user = self._int_quote_user()
        nxt = _int_safe_quote_path(post.get("next"))
        if not user:
            return request.redirect("/my")
        if request.httprequest.method == "POST":
            user._int_finish_quote_tutorial()
            if request.httprequest.headers.get("X-Requested-With") == "XMLHttpRequest":
                return request.make_response("", status=204)
        return request.redirect(nxt)

    @route("/my/customer-quotes/settings", type="http", auth="user", website=True, methods=["GET", "POST"], sitemap=False)
    def int_customer_quote_settings(self, **post):
        """Quote Settings tab: default price, logo, subheading, accent and footer. Owner only."""
        user = self._int_quote_owner()
        if not user:
            return _int_redirect("/my/customer-quotes", _("Only the account owner can change quote settings."))
        if request.httprequest.method == "POST":
            upload = request.httprequest.files.get("logo")
            logo = None
            if upload and upload.filename:
                # One byte past the limit, so a big file is refused without reading all of it.
                logo = (upload.filename, upload.read(MAX_LOGO_BYTES + 1))
            try:
                with request.env.cr.savepoint():
                    request.env["res.partner"]._int_set_quote_settings(user, post, logo=logo)
            except (UserError, AccessError) as exc:
                return _int_redirect("/my/customer-quotes/settings", exc.args[0])
            return request.redirect("/my/customer-quotes/settings?saved=1")
        commercial = user.partner_id.commercial_partner_id
        basis = commercial.int_quote_price_basis if commercial.int_quote_price_basis in QUOTE_BASES else "map"
        image = commercial.sudo().image_256 if commercial.sudo().image_1920 else False
        accent = commercial._int_quote_accent()
        return request.render("int_sale_customizations.portal_customer_quote_settings", {
            "page_name": "int_quote_prices",
            "commercial": commercial,
            "int_basis": basis,
            "int_discount": int_percent_text(commercial.int_quote_discount),
            "int_logo": image_data_uri(image) if image else False,
            "int_accent": accent,
            "int_accent_text": commercial._int_quote_accent_text(),
            "int_accents": QUOTE_ACCENTS,
            "int_show_options": QUOTE_SHOW_OPTIONS,
            "int_accent_custom": accent not in dict(QUOTE_ACCENTS),
            "int_quote_tab": "settings",
            "int_saved": bool(post.get("saved")),
            "int_error": post.get("int_error") or "",
        })

    @route("/my/customer-quotes/products", type="http", auth="user", website=True, methods=["GET"], sitemap=False)
    def int_customer_quote_products(self, q="", quote_id=None, **kwargs):
        """Customer price only. The payload is PUBLIC_PRODUCT_KEYS plus a label and image."""
        user = self._int_quote_user()
        if not user or not quote_id:
            return request.make_json_response({"products": []}, status=403 if not user else 200)
        company = self._int_quote_company()
        quote = request.env["int.dealer.quote"]._int_for_user(user, company, quote_id)
        if len(quote) != 1:
            return request.make_json_response({"products": []})
        currency = quote.currency_id or company.currency_id
        products = []
        for product in quote._int_find_products(company, q, request.website):
            choice = quote._int_product_choice(product)
            payload = {key: choice[key] for key in PUBLIC_PRODUCT_KEYS}
            payload["price_label"] = formatLang(request.env, choice["price"], currency_obj=currency)
            payload["image"] = "/web/image/product.product/%s/image_128" % product.id
            show_msrp = (choice["msrp"] or 0) > (choice["price"] or 0)
            if show_msrp:
                payload["msrp_label"] = formatLang(request.env, choice["msrp"], currency_obj=currency)
            products.append(payload)
        return request.make_json_response({"products": products})

    @route("/my/customer-quotes/<int:quote_id>/pdf", type="http", auth="user", website=True, sitemap=False)
    def int_customer_quote_pdf(self, quote_id, download=None, **kwargs):
        """The quote as the dealer's own PDF. Owner and Buyer only, and only their company's quotes."""
        user = self._int_quote_user()
        if not user:
            return request.redirect("/my")
        quote = request.env["int.dealer.quote"]._int_for_user(user, self._int_quote_company(), quote_id)
        if not quote:
            return request.not_found()
        response = self._show_report(
            quote, "pdf", "int_sale_customizations.action_report_int_dealer_quote", download=bool(download),
        )
        # Print opens the PDF in a new tab; give it "Q0001 - Jeff" as its title.
        response.set_data(int_pdf_with_title(response.get_data(), quote._int_pdf_title()))
        return response

    def _int_cart_product_lines(self, cart):
        """Product lines already in the website cart. Delivery is not one of them."""
        if not cart:
            return request.env["sale.order.line"]
        return cart.order_line.filtered(
            lambda line: line.product_id and not line.display_type and not line.is_delivery
        )

    @route(
        "/my/customer-quotes/<int:quote_id>/delete",
        type="http", auth="user", website=True, methods=["POST"], sitemap=False,
    )
    def int_customer_quote_delete(self, quote_id, **post):
        user = self._int_quote_user()
        if not user:
            return request.redirect("/my")
        quote = request.env["int.dealer.quote"]._int_for_user(
            user, self._int_quote_company(), quote_id,
        )
        if quote:
            quote.sudo().unlink()
        return request.redirect("/my/customer-quotes")

    @route(
        "/my/customer-quotes/<int:quote_id>/cart",
        type="http", auth="user", website=True, methods=["POST"], sitemap=False,
    )
    def int_customer_quote_cart(self, quote_id, mode=None, **post):
        """Put the quote's products in the dealer cart. Labor and other charges stay on the quote."""
        user = self._int_quote_user()
        path = "/my/customer-quotes/%s" % quote_id
        if not user:
            return request.redirect("/my")
        if not user.int_portal_can("place_orders"):
            return _int_redirect(path, _("You can't add quotes to the cart."))
        quote = request.env["int.dealer.quote"]._int_for_user(
            user, self._int_quote_company(), quote_id,
        )
        if not quote:
            return request.redirect("/my/customer-quotes")
        products = quote._int_product_lines().filtered(
            lambda line: line.product_id and line.quantity > 0
        )
        if not products:
            return _int_redirect(path, _("Add a product to this quote before adding it to the cart."))
        website = request.website
        cart = website._get_and_cache_current_cart()
        existing = self._int_cart_product_lines(cart)
        if existing and mode not in ("replace", "combine"):
            return request.redirect("%s?cart=choose" % path)
        try:
            if not cart:
                cart = website._create_cart()
            if mode == "replace":
                existing.sudo().unlink()
            for line in products:
                cart._cart_add(product_id=line.product_id.id, quantity=line.quantity)
        except (UserError, AccessError, ValidationError) as exc:
            return _int_redirect(path, exc.args[0] if exc.args else _("Could not add this quote to the cart."))
        return request.redirect("/shop/cart")

    @route(
        "/my/customer-quotes/<int:quote_id>",
        type="http", auth="user", website=True, methods=["GET", "POST"], sitemap=False,
    )
    def int_customer_quote(self, quote_id, **post):
        user = self._int_quote_user()
        if not user:
            return request.redirect("/my")
        company = self._int_quote_company()
        Quote = request.env["int.dealer.quote"]
        quote = Quote._int_for_user(user, company, quote_id)
        if not quote:
            return request.redirect("/my/customer-quotes")
        if request.httprequest.method == "POST":
            xhr = request.httprequest.headers.get("X-Requested-With") == "XMLHttpRequest"
            try:
                quote._int_apply(user, post, website=request.website)
            except (UserError, AccessError) as exc:
                if xhr:
                    return request.make_json_response({"error": exc.args[0]}, status=400)
                return _int_redirect("/my/customer-quotes/%s" % quote.id, exc.args[0])
            # Adding a product or a charge posts only that line (not the rest of the
            # editor), so other edits stay unsaved until Save. The page inserts the line.
            added = request.env["int.dealer.quote.line"]
            if xhr and post.get("intent") == "custom":
                added = quote._int_fee_lines()[-1:]
            elif xhr and post.get("add_product"):
                product_id = int(post.get("product_id") or 0)
                added = quote._int_product_lines().filtered(
                    lambda line: line.product_id.id == product_id
                )[:1]
            if added:
                html = request.env["ir.qweb"]._render(
                    "int_sale_customizations.portal_customer_quote_line",
                    {
                        "line": added,
                        "quote": quote,
                        "int_money": {
                            "widget": "monetary",
                            "display_currency": quote.currency_id,
                        },
                    },
                )
                return request.make_json_response({"line_html": str(html), "line_id": added.id})
            if xhr:
                return request.make_json_response({"ok": True})
            return request.redirect("/my/customer-quotes/%s" % quote.id)
        products, charges = quote._int_amounts()
        return request.render("int_sale_customizations.portal_customer_quote", {
            "page_name": "int_customer_quote",
            "quote": quote,
            "int_products_total": products,
            "int_charges_total": charges,
            "addresses": Quote._int_customer_addresses(quote.partner_id),
            "int_show_tutorial": not user.int_quote_tutorial_done,
            "int_error": post.get("int_error") or "",
            "int_cart_count": len(self._int_cart_product_lines(request.website._get_and_cache_current_cart())),
            "int_cart_choice": post.get("cart") == "choose",
        })
