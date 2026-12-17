from odoo.tests import HttpCase, tagged


@tagged("-at_install", "post_install")
class TestProductSku(HttpCase):
    """SPEC decision 82: broadest shop category and SKU on tiles; SKU with Copy on the page."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Category = cls.env["product.public.category"]
        cls.parent = Category.create({"name": "Sku Test Wiring"})
        cls.child = Category.create({"name": "Sku Test Bus Bars", "parent_id": cls.parent.id})
        cls.product = cls.env["product.template"].create({
            "name": "Sku Test Bus Bar 250A",
            "default_code": "SKUTEST-250",
            "list_price": 10.0,
            "is_published": True,
            "website_published": True,
            "public_categ_ids": [(6, 0, cls.child.ids)],
        })

    def test_broadest_category_and_sku(self):
        self.assertEqual(self.product._int_shop_category(), self.parent)
        self.assertEqual(self.product._int_sku(), "SKUTEST-250")
        bare = self.env["product.template"].create({"name": "Sku Test No Category"})
        self.assertFalse(bare._int_shop_category())
        self.assertEqual(bare._int_sku(), "")

    def test_product_page_shows_sku_with_copy(self):
        response = self.url_open(self.product.website_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("o_int_sku_page", response.text)
        self.assertIn('data-sku="SKUTEST-250"', response.text)
