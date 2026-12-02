from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDealerPrices(TransactionCase):
    """Dealer Prices on the product form and list come from pricelists ticked Show on Products."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.currency = cls.company.currency_id
        cls.dealer_1 = cls._pricelist("Test Dealer A", 30, show=True, sequence=1)
        cls.dealer_2 = cls._pricelist("Test Dealer B", 40, show=True, sequence=2)
        cls.hidden = cls._pricelist("Test Not Shown", 50, show=False)
        other_company = cls.env["res.company"].create({"name": "Dealer Prices Other Co"})
        cls.other = cls._pricelist("Test Other Company", 60, show=True, company=other_company)
        cls.product = cls.env["product.template"].create({"name": "Dealer price battery", "list_price": 100.0})

    @classmethod
    def _pricelist(cls, name, percent, show, sequence=16, company=None):
        return cls.env["product.pricelist"].create({
            "name": name,
            "sequence": sequence,
            "currency_id": cls.currency.id,
            "company_id": (company or cls.company).id,
            "int_show_on_products": show,
            "item_ids": [Command.create({
                "applied_on": "3_global",
                "compute_price": "percentage",
                "percent_price": percent,
            })],
        })

    def _shown(self, template):
        """[(pricelist name, [(label, price)])] for this company, ignoring pricelists not made here."""
        mine = self.dealer_1 | self.dealer_2 | self.hidden | self.other
        return [
            (pl.name, [(label, round(price, 2)) for label, price in lines])
            for pl, lines in template._int_dealer_price_rows()[template.id]
            if pl in mine
        ]

    def test_ticked_pricelists_show_their_price(self):
        self.assertEqual(self._shown(self.product), [
            ("Test Dealer A", [("", 70.0)]),
            ("Test Dealer B", [("", 60.0)]),
        ])

    def test_price_follows_the_pricelist(self):
        self.dealer_1.item_ids.percent_price = 25
        self.assertEqual(self._shown(self.product)[0], ("Test Dealer A", [("", 75.0)]))

    def test_unticked_and_other_company_pricelists_are_left_out(self):
        names = [name for name, _lines in self._shown(self.product)]
        self.assertNotIn("Test Not Shown", names)
        self.assertNotIn("Test Other Company", names)

    def test_form_and_list_fields(self):
        self.env["product.pricelist"].search([
            ("int_show_on_products", "=", True),
            ("id", "not in", (self.dealer_1 | self.dealer_2 | self.other).ids),
        ]).int_show_on_products = False
        self.product.invalidate_recordset()
        text = self.product.int_dealer_prices
        self.assertIn("Test Dealer A", text)
        self.assertIn("Test Dealer B", text)
        self.assertNotIn("Test Not Shown", text)
        self.assertIn("70.00", text)
        self.assertIn("60.00", text)
        self.assertIn("Test Dealer A", str(self.product.int_dealer_prices_html))
        self.assertIn("<table", str(self.product.int_dealer_prices_html))

    def test_nothing_ticked_shows_nothing(self):
        self.env["product.pricelist"].search([("int_show_on_products", "=", True)]).int_show_on_products = False
        self.product.invalidate_recordset()
        self.assertFalse(self.product.int_dealer_prices)
        self.assertFalse(self.product.int_dealer_prices_html)

    def test_variants_priced_differently_are_listed_one_by_one(self):
        size = self.env["product.attribute"].create({
            "name": "Dealer price size",
            "value_ids": [Command.create({"name": "Small"}), Command.create({"name": "Large"})],
        })
        template = self.env["product.template"].create({
            "name": "Dealer price kit",
            "list_price": 100.0,
            "attribute_line_ids": [Command.create({
                "attribute_id": size.id,
                "value_ids": [Command.set(size.value_ids.ids)],
            })],
        })
        large = template.attribute_line_ids.product_template_value_ids.filtered(lambda v: v.name == "Large")
        large.price_extra = 100.0
        dealer_a = dict(self._shown(template))["Test Dealer A"]
        self.assertEqual(sorted(dealer_a), [("Large", 140.0), ("Small", 70.0)])

    def test_same_priced_variants_show_one_price(self):
        size = self.env["product.attribute"].create({
            "name": "Dealer price colour",
            "value_ids": [Command.create({"name": "Black"}), Command.create({"name": "White"})],
        })
        template = self.env["product.template"].create({
            "name": "Dealer price panel",
            "list_price": 100.0,
            "attribute_line_ids": [Command.create({
                "attribute_id": size.id,
                "value_ids": [Command.set(size.value_ids.ids)],
            })],
        })
        self.assertEqual(dict(self._shown(template))["Test Dealer A"], [("", 70.0)])

    def test_variant_shows_its_own_price(self):
        size = self.env["product.attribute"].create({
            "name": "Dealer price capacity",
            "value_ids": [Command.create({"name": "100Ah"}), Command.create({"name": "200Ah"})],
        })
        template = self.env["product.template"].create({
            "name": "Dealer price cell",
            "list_price": 100.0,
            "attribute_line_ids": [Command.create({
                "attribute_id": size.id,
                "value_ids": [Command.set(size.value_ids.ids)],
            })],
        })
        big = template.attribute_line_ids.product_template_value_ids.filtered(lambda v: v.name == "200Ah")
        big.price_extra = 100.0
        variant = template.product_variant_ids.filtered(lambda p: big in p.product_template_attribute_value_ids)
        variant.invalidate_recordset()
        self.assertIn("Test Dealer A", variant.int_dealer_prices)
        self.assertIn("140.00", variant.int_dealer_prices)
        self.assertNotIn("70.00", variant.int_dealer_prices)

    def test_on_every_product_form(self):
        """Sales, Inventory and Purchase open the same template form; variants have their own."""
        for model, view in (
            ("product.template", "product.product_template_only_form_view"),
            ("product.product", "product.product_normal_form_view"),
        ):
            arch = self.env[model].get_view(self.env.ref(view).id, "form")["arch"]
            self.assertIn("int_dealer_prices_html", arch, view)

    def _set_columns(self):
        """Dealer A in column 1, Dealer B in column 2; whatever the database had is cleared."""
        self.env["product.pricelist"].with_context(active_test=False).search(
            [("int_list_column", "!=", False)]
        ).int_list_column = False
        self.dealer_1.int_list_column = "1"
        self.dealer_2.int_list_column = "2"

    def test_each_pricelist_gets_its_own_list_column(self):
        self._set_columns()
        self.product.invalidate_recordset()
        self.assertAlmostEqual(self.product.int_dealer_price_1, 70.0)
        self.assertAlmostEqual(self.product.int_dealer_price_2, 60.0)
        self.assertFalse(self.product.int_dealer_price_3)
        variant = self.product.product_variant_id
        variant.invalidate_recordset()
        self.assertAlmostEqual(variant.int_dealer_price_1, 70.0)

    def test_two_pricelists_cannot_share_a_column(self):
        self._set_columns()
        with self.assertRaises(ValidationError):
            self.hidden.int_list_column = "1"
        # Another company's pricelist may use the same column.
        self.other.int_list_column = "1"

    def test_list_columns_are_in_both_lists(self):
        for model, view, field in (
            ("product.template", "product.product_template_tree_view", "int_dealer_price_3"),
            ("product.product", "product.product_product_tree_view", "int_dealer_price_3"),
        ):
            arch = self.env[model].get_view(self.env.ref(view).id, "list")["arch"]
            self.assertIn(field, arch, view)
