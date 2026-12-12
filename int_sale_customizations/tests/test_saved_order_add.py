from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestSavedOrderAdd(HttpCase):
    """Add to Saved Order in the shop (SPEC decision 73): dealers only, Owner and Buyer, and
    dealers have no wishlist."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env.ref("website.default_website")
        cls.company = cls.website.company_id
        cls.company.int_max_favorites = 25
        public = cls.env.ref("base.public_user").partner_id.commercial_partner_id
        cls.public_pl = public.with_company(cls.company).property_product_pricelist
        if not cls.public_pl:
            cls.public_pl = cls.env["product.pricelist"].create({"name": "Saved Add Public"})
            public.with_company(cls.company).specific_property_product_pricelist = cls.public_pl
        cls.dealer_pl = cls.env["product.pricelist"].create({"name": "Saved Add Dealer"})

        cls.dealer = cls._company("Saved Add Dealer Co", cls.dealer_pl)
        cls.other_dealer = cls._company("Saved Add Other Co", cls.dealer_pl)
        cls.retail = cls._company("Saved Add Retail Co", cls.public_pl)
        cls.owner = cls._login(cls.dealer, "saved-add-owner@example.com", "owner")
        cls.buyer = cls._login(cls.dealer, "saved-add-buyer@example.com", "buyer")
        cls.accountant = cls._login(cls.dealer, "saved-add-accountant@example.com", "accountant")
        cls.other_owner = cls._login(cls.other_dealer, "saved-add-other@example.com", "owner")
        cls.retail_owner = cls._login(cls.retail, "saved-add-retail@example.com", "owner")

        cls.panel = cls._product("Zqxsaved Panel", "INT-SAVED-PNL")
        cls.cable = cls._product("Zqxsaved Cable", "INT-SAVED-CBL")
        cls.hidden = cls._product("Zqxsaved Hidden", "INT-SAVED-HID", published=False)
        cls.Favorite = cls.env["int.favorite.order"]

    @classmethod
    def _company(cls, name, pricelist):
        partner = cls.env["res.partner"].create({"name": name, "is_company": True})
        partner.with_company(cls.company).specific_property_product_pricelist = pricelist
        return partner

    @classmethod
    def _login(cls, company_partner, login, role):
        contact = cls.env["res.partner"].create({"name": login.split("@")[0], "parent_id": company_partner.id, "email": login})
        contact.sudo().write({"int_portal_role": role})
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": contact.name,
            "login": login,
            "password": login,
            "email": login,
            "partner_id": contact.id,
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })

    @classmethod
    def _product(cls, name, code, published=True):
        template = cls.env["product.template"].create({
            "name": name, "type": "consu", "list_price": 100, "sale_ok": True, "default_code": code,
        })
        if "is_published" in template._fields:
            template.is_published = published
        return template.product_variant_id

    def _add(self, user, product, qty=1, favorite_id=None, name=None):
        return self.Favorite._int_add_product(
            user, self.company, self.website, product.id, qty, favorite_id=favorite_id, name=name,
        )

    def test_add_to_a_new_saved_order_then_to_it_again(self):
        with self.assertRaises(UserError):
            self._add(self.owner, self.panel)  # a new one needs a name
        saved = self._add(self.owner, self.panel, 2, name="  Van   kit ")
        self.assertEqual((saved.name, saved.partner_id), ("Van kit", self.dealer))
        self.assertEqual(saved.line_ids.product_id, self.panel)
        # The buyer shares it; the same product adds to its quantity.
        again = self._add(self.buyer, self.panel, 3, favorite_id=saved.id)
        self.assertEqual(again, saved)
        self.assertEqual(saved.line_ids.quantity, 5)
        self._add(self.buyer, self.cable, 1, favorite_id=saved.id)
        self.assertEqual(saved.line_ids.product_id, self.panel | self.cable)

    def test_only_dealer_owners_and_buyers_on_their_own_saved_orders(self):
        saved = self._add(self.owner, self.panel, name="Mine")
        for user in (self.accountant, self.retail_owner):
            with self.assertRaises(UserError):
                self._add(user, self.panel, name="Nope")
        with self.assertRaises(UserError):
            self._add(self.other_owner, self.cable, favorite_id=saved.id)
        self.assertEqual(saved.line_ids.product_id, self.panel)
        with self.assertRaises(UserError):
            self._add(self.owner, self.hidden, name="Hidden")
        with self.assertRaises(UserError):
            self._add(self.owner, self.panel, qty=0, favorite_id=saved.id)

    def test_the_saved_order_limit_applies_to_new_ones(self):
        self.company.int_max_favorites = 1
        saved = self._add(self.owner, self.panel, name="Only one")
        with self.assertRaises(UserError):
            self._add(self.owner, self.cable, name="Second")
        self._add(self.owner, self.cable, favorite_id=saved.id)

    def test_route_adds_and_explains_refusals(self):
        self.authenticate(self.buyer.login, self.buyer.login)
        result = self.make_jsonrpc_request("/shop/int_saved_order/add", {
            "product_id": self.panel.id, "quantity": 2, "favorite_id": "new", "name": "Route kit",
        })
        saved = self.Favorite._int_for_user(self.buyer, self.company, result["id"])
        self.assertEqual((saved.name, saved.line_ids.quantity), ("Route kit", 2))
        self.assertEqual(result["url"], f"/my/favorites?open={saved.id}")
        self.assertIn("2", result["count_label"])

        refused = self.make_jsonrpc_request("/shop/int_saved_order/add", {
            "product_id": self.panel.id, "quantity": 1, "favorite_id": "new", "name": "",
        })
        self.assertIn("error", refused)
        theirs = self._add(self.other_owner, self.cable, name="Theirs")
        refused = self.make_jsonrpc_request("/shop/int_saved_order/add", {
            "product_id": self.panel.id, "quantity": 1, "favorite_id": theirs.id,
        })
        self.assertIn("error", refused)
        self.assertEqual(theirs.line_ids.product_id, self.cable)

    def test_dealers_get_the_button_and_no_wishlist(self):
        self.authenticate(self.owner.login, self.owner.login)
        shop = self.url_open("/shop?search=Zqxsaved")
        self.assertEqual(shop.status_code, 200)
        self.assertIn("js-int-saved-add", shop.text)
        self.assertIn('id="int_saved_add_modal"', shop.text)
        self.assertNotIn('data-action="o_wishlist"', shop.text)
        self.assertNotIn("o_wsale_my_wish", shop.text)  # no header heart, even with old wishlist items
        self.assertIn("o_int_my_portal_mobile", shop.text)  # My Portal icon beside the cart on phones
        page = self.url_open(self.panel.product_tmpl_id.website_url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('data-int-page="1"', page.text)
        self.assertNotIn('data-action="o_wishlist"', page.text)
        wishlist = self.url_open("/shop/wishlist", allow_redirects=False)
        self.assertEqual(wishlist.status_code, 303)
        self.assertTrue(wishlist.headers["Location"].endswith("/my/favorites"))

    def test_accountants_retail_and_visitors_get_no_button(self):
        for login in (self.accountant.login, self.retail_owner.login, None):
            if login:
                self.authenticate(login, login)
            else:
                self.authenticate(None, None)
            shop = self.url_open("/shop?search=Zqxsaved")
            self.assertEqual(shop.status_code, 200)
            self.assertNotIn("js-int-saved-add", shop.text)
            self.assertNotIn('id="int_saved_add_modal"', shop.text)
            if login is None:
                self.assertNotIn("o_int_my_portal_mobile", shop.text)
        # Retail keeps the wishlist page.
        self.authenticate(self.retail_owner.login, self.retail_owner.login)
        self.assertEqual(self.url_open("/shop/wishlist", allow_redirects=False).status_code, 200)

    def test_my_portal_saved_orders_tile_for_dealers_only(self):
        """SPEC decision 74: every dealer login gets the Saved Orders tile; retail doesn't."""
        for login in (self.owner.login, self.accountant.login):
            self.authenticate(login, login)
            home = self.url_open("/my/home")
            self.assertEqual(home.status_code, 200)
            self.assertIn('href="/my/favorites"', home.text)
            self.assertIn("portal-saved-orders.svg", home.text)
            # Second tile: straight after Your Orders, before Invoices.
            tiles = home.text.index('id="portal_client_category"')
            orders = home.text.index('href="/my/orders"', tiles)
            saved = home.text.index('href="/my/favorites"', tiles)
            self.assertLess(orders, saved)
            self.assertLess(saved, home.text.index('href="/my/invoices', tiles))
        self.authenticate(self.retail_owner.login, self.retail_owner.login)
        self.assertNotIn("portal-saved-orders.svg", self.url_open("/my/home").text)
