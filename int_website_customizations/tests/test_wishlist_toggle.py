import re

from odoo.fields import Command
from odoo.tests import HttpCase, tagged


@tagged("-at_install", "post_install")
class TestWishlistToggle(HttpCase):
    """SPEC decision 69: a second click on the heart removes the product, only from the
    visitor's own wishlist."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        company = cls.website.company_id
        Template = cls.env["product.template"]
        cls.panel = Template.create({
            "name": "Toggle Heart Panel", "sale_ok": True, "is_published": True, "list_price": 100,
            "website_id": cls.website.id,
        })
        cls.inverter = Template.create({
            "name": "Toggle Heart Inverter", "sale_ok": True, "is_published": True, "list_price": 200,
            "website_id": cls.website.id,
        })
        cls.user = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Heart Customer",
            "login": "heart-customer",
            "password": "heart-customer-pass",
            "company_id": company.id,
            "company_ids": [Command.set([company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })
        cls.other = cls.env["res.partner"].create({"name": "Someone Else's Heart"})
        Wishlist = cls.env["product.wishlist"].sudo()
        cls.mine_panel = Wishlist.create({
            "partner_id": cls.user.partner_id.id, "product_id": cls.panel.product_variant_id.id,
            "website_id": cls.website.id, "price": 100,
        })
        cls.mine_inverter = Wishlist.create({
            "partner_id": cls.user.partner_id.id, "product_id": cls.inverter.product_variant_id.id,
            "website_id": cls.website.id, "price": 200,
        })
        cls.theirs = Wishlist.create({
            "partner_id": cls.other.id, "product_id": cls.panel.product_variant_id.id,
            "website_id": cls.website.id, "price": 100,
        })

    def _remove(self, **params):
        return self.make_jsonrpc_request("/shop/wishlist/int_remove_product", params)

    def test_signed_in_removes_own_variant_only(self):
        self.authenticate("heart-customer", "heart-customer-pass")
        removed = self._remove(product_id=self.panel.product_variant_id.id)
        self.assertEqual(removed, [self.panel.product_variant_id.id])
        self.assertFalse(self.mine_panel.exists())
        self.assertTrue(self.theirs.exists(), "Another partner's wishlist is never touched.")
        self.assertTrue(self.mine_inverter.exists())

    def test_card_heart_removes_by_template(self):
        self.authenticate("heart-customer", "heart-customer-pass")
        removed = self._remove(product_template_id=self.inverter.id)
        self.assertEqual(removed, [self.inverter.product_variant_id.id])
        self.assertFalse(self.mine_inverter.exists())
        self.assertTrue(self.mine_panel.exists())

    def test_bad_input_removes_nothing(self):
        self.authenticate("heart-customer", "heart-customer-pass")
        self.assertEqual(self._remove(product_id="abc"), [])
        self.assertEqual(self._remove(), [])
        self.assertEqual(self._remove(product_id=-4), [])
        self.assertTrue(self.mine_panel.exists() and self.mine_inverter.exists())

    def test_signed_out_removes_only_this_sessions_hearts(self):
        variant = self.inverter.product_variant_id
        self.make_jsonrpc_request("/shop/wishlist/add", {"product_id": variant.id})
        session_wish = self.env["product.wishlist"].sudo().search([
            ("partner_id", "=", False), ("product_id", "=", variant.id),
        ])
        self.assertEqual(len(session_wish), 1)
        # The signed-in customer's heart for the panel is not this session's.
        self.assertEqual(self._remove(product_id=self.panel.product_variant_id.id), [])
        self.assertTrue(self.mine_panel.exists() and self.theirs.exists())
        self.assertEqual(self._remove(product_id=variant.id), [variant.id])
        self.assertFalse(session_wish.exists())
        self.assertTrue(self.mine_inverter.exists())

    def test_wishlisted_heart_stays_clickable(self):
        self.authenticate("heart-customer", "heart-customer-pass")
        page = self.url_open(f"/shop/{self.panel.id}")
        self.assertEqual(page.status_code, 200)
        heart = re.search(r"<a[^>]*data-action=\"o_wishlist\"[^>]*>", page.text)
        self.assertTrue(heart, "The product page shows the heart.")
        self.assertNotIn("disabled", heart.group(0))
        self.assertIn("o_in_wishlist", heart.group(0))
        self.assertIn('aria-pressed="true"', heart.group(0))
        self.assertIn("Remove from wishlist", heart.group(0))
