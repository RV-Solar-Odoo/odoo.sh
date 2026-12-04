from urllib.parse import urlsplit

from odoo import http
from odoo.fields import Command
from odoo.tests import HttpCase, tagged


@tagged("-at_install", "post_install")
class TestDealerLogin(HttpCase):
    """Approved dealers land on My Portal after signing in; everyone else as before."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        company = cls.website.company_id
        public_partner = cls.env.ref("base.public_user").partner_id
        public_pl = public_partner.with_company(company).property_product_pricelist
        if not public_pl:
            public_pl = cls.env["product.pricelist"].create({"name": "Login Public"})
            public_partner.with_company(company).specific_property_product_pricelist = public_pl
        dealer_pl = cls.env["product.pricelist"].create({"name": "Login Dealer"})
        for key, pricelist in (("dealer", dealer_pl), ("retail", public_pl)):
            partner = cls.env["res.partner"].create({"name": f"Login {key}"})
            partner.with_company(company).specific_property_product_pricelist = pricelist
            cls.env["res.users"].with_context(no_reset_password=True).create({
                "name": partner.name,
                "login": f"login-{key}",
                "password": f"login-{key}-pass",
                "partner_id": partner.id,
                "company_id": company.id,
                "company_ids": [Command.set([company.id])],
                "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
            })

    def _sign_in(self, key, redirect=""):
        self.authenticate(None, None)
        response = self.url_open("/web/login", data={
            "login": f"login-{key}",
            "password": f"login-{key}-pass",
            "redirect": redirect,
            "csrf_token": http.Request.csrf_token(self),
        }, allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        return response.headers["Location"]

    def assertLandsOn(self, location, path):
        self.assertEqual(urlsplit(location).path, path)

    def test_dealer_lands_on_my_portal(self):
        for redirect in ("", "/"):
            self.assertLandsOn(self._sign_in("dealer", redirect), "/my-portal")

    def test_my_portal_has_its_own_address_and_old_links_forward(self):
        self.authenticate("login-dealer", "login-dealer-pass")
        for old in ("/my", "/my/home", "/my/home?foo=1"):
            response = self.url_open(old, allow_redirects=False)
            self.assertIn(response.status_code, (301, 302, 303), old)
            self.assertLandsOn(response.headers["Location"], "/my-portal")
        page = self.url_open("/my-portal")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(urlsplit(page.url).path, "/my-portal")

    def test_dealer_sign_in_from_another_page_goes_back_there(self):
        self.assertLandsOn(self._sign_in("dealer", "/shop/cart"), "/shop/cart")

    def test_retail_customer_home_page_redirect_is_kept(self):
        self.assertLandsOn(self._sign_in("retail", "/"), "/")
