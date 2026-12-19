import base64
import io

from odoo import Command, http
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.int_sale_customizations.controllers.quote import PUBLIC_PRODUCT_KEYS
from odoo.addons.int_sale_customizations.models.dealer_quote import CUSTOMER_PRICE_KEYS
from odoo.addons.int_sale_customizations.models.res_partner import int_readable_accent

# A 1x1 transparent PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@tagged("post_install", "-at_install")
class TestDealerQuotes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Quote = cls.env["int.dealer.quote"]
        cls.battery = cls._product("Customer Quote Battery", 200, 150, "INT-QTE-BAT")
        cls.cable = cls._product("Customer Quote Cable", 40, 30, "INT-QTE-CBL")
        cls.bare = cls._product("Customer Quote Bare", 80, 0, "INT-QTE-BARE")
        cls.hidden = cls._product("Customer Quote Hidden", 10, 10, "INT-QTE-HIDDEN", published=False)
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Customer Quote Wholesale",
            "currency_id": cls.company.currency_id.id,
            "item_ids": [Command.create({
                "applied_on": "3_global",
                "compute_price": "percentage",
                "percent_price": 50,
            })],
        })
        cls.dealer = cls.env["res.partner"].create({"name": "Quote Dealer", "is_company": True})
        cls.other = cls.env["res.partner"].create({"name": "Other Quote Dealer", "is_company": True})
        dealer = cls.dealer.with_company(cls.company).sudo()
        values = {"property_product_pricelist": cls.pricelist.id}
        if "specific_property_product_pricelist" in dealer._fields:
            values["specific_property_product_pricelist"] = cls.pricelist.id
        dealer.write(values)
        cls.owner = cls._portal(cls.dealer, "quote-owner@example.com", "owner")
        cls.buyer = cls._portal(
            cls.env["res.partner"].create({"name": "Quote Buyer", "parent_id": cls.dealer.id}),
            "quote-buyer@example.com", "buyer",
        )
        cls.viewer = cls._portal(
            cls.env["res.partner"].create({"name": "Quote Viewer", "parent_id": cls.dealer.id}),
            "quote-viewer@example.com", "viewer",
        )
        cls.stranger = cls._portal(cls.other, "quote-stranger@example.com", "owner")

    @classmethod
    def _product(cls, name, price, map_price, code, published=True):
        template = cls.env["product.template"].create({
            "name": name,
            "type": "consu",
            "list_price": price,
            "map_price": map_price,
            "sale_ok": True,
            "taxes_id": [Command.clear()],
        })
        if "is_published" in template._fields:
            template.is_published = published
        if "website_published" in template._fields:
            template.website_published = published
        template.product_variant_id.default_code = code
        return template.product_variant_id

    @classmethod
    def _portal(cls, partner, login, role):
        partner.sudo().write({"int_portal_role": role})
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": partner.name,
            "login": login,
            "email": login,
            "partner_id": partner.id,
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })

    def _quote(self, user=None, customer="Pat Retail"):
        return self.Quote.with_user(user or self.buyer)._int_create(
            user or self.buyer, self.company, customer, email="pat@example.com", phone="555",
        )

    def test_a_new_quote_belongs_to_the_dealer_and_starts_at_map(self):
        with self.assertRaises(UserError):
            self.Quote._int_create(self.viewer, self.company, "Nope")
        quote = self._quote()
        self.assertEqual(quote.name, "Q0001")
        self.assertEqual(quote.partner_id, self.dealer)
        self.assertEqual(quote.company_id, self.company)
        self.assertEqual(quote.price_basis, "map")
        self.assertEqual(quote.customer_email, "pat@example.com")
        self.assertTrue(quote.valid_until)
        again = self._quote(customer="Second")
        self.assertEqual(again.name, "Q0002")

    def test_search_price_is_the_customer_price_and_not_wholesale(self):
        self.assertEqual(PUBLIC_PRODUCT_KEYS, CUSTOMER_PRICE_KEYS)
        self.assertFalse(set(PUBLIC_PRODUCT_KEYS) & {"cost", "dealer_cost", "wholesale"})
        quote = self._quote()
        choice = quote._int_product_choice(self.battery)
        self.assertEqual(set(choice), set(CUSTOMER_PRICE_KEYS))
        self.assertEqual(choice["price"], 150.0)
        self.assertEqual(choice["msrp"], 200.0)
        self.assertFalse(choice["map_missing"])
        self.assertEqual(choice["sku"], "INT-QTE-BAT")
        self.assertAlmostEqual(quote._int_wholesale(self.battery, 1), 100.0)
        self.assertNotEqual(choice["price"], quote._int_wholesale(self.battery, 1))
        found = self.Quote._int_find_products(self.company, "INT-QTE-BAT")
        self.assertIn(self.battery, found)
        self.assertFalse(self.Quote._int_find_products(self.company, "INT-QTE-HIDDEN"))
        # Clicking into an empty search box lists products straight away.
        browse = self.Quote._int_find_products(self.company, "")
        self.assertTrue(browse)
        # The whole catalog, not a first page.
        self.assertIn(self.battery, browse)

    def test_a_product_without_map_uses_msrp(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.bare.id)})
        line = quote.line_ids
        self.assertEqual(line.unit_price, 80.0)
        self.assertTrue(line.map_missing)
        self.assertFalse(line.below_map)
        self.assertFalse(line.price_manual)
        choice = quote._int_product_choice(self.bare)
        self.assertEqual(choice["price"], 80.0)
        self.assertTrue(choice["map_missing"])

    def test_the_quote_pdf_is_titled_with_the_quote_and_customer(self):
        from odoo.tools.pdf import PdfFileReader, PdfFileWriter
        from odoo.addons.int_sale_customizations.models.dealer_quote import int_pdf_with_title
        quote = self._quote(customer="Jeff")
        self.assertEqual(quote._int_pdf_title(), "%s - Jeff" % quote.name)
        writer = PdfFileWriter()
        (getattr(writer, "add_blank_page", None) or writer.addBlankPage)(72, 72)
        blank = io.BytesIO()
        writer.write(blank)
        titled = int_pdf_with_title(blank.getvalue(), quote._int_pdf_title())
        reader = PdfFileReader(io.BytesIO(titled))
        info = getattr(reader, "metadata", None) or reader.getDocumentInfo()
        self.assertEqual(info["/Title"], "%s - Jeff" % quote.name)
        self.assertEqual(int_pdf_with_title(b"not a pdf", "Q1 - Jeff"), b"not a pdf")

    def test_adding_a_product_alone_keeps_the_other_saved_values(self):
        # The editor posts only the new product when one is added, so the rest stays as saved.
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        battery = quote.line_ids.filtered(lambda line: line.product_id == self.battery)
        quote._int_apply(self.buyer, {
            "notes": "Install Friday",
            "qty_%s" % battery.id: "3",
            "price_%s" % battery.id: "140",
        })
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.cable.id)})
        self.assertEqual(quote.notes, "Install Friday")
        self.assertEqual(battery.quantity, 3)
        self.assertEqual(battery.unit_price, 140.0)
        self.assertEqual(len(quote.line_ids), 2)
        cable = quote.line_ids.filtered(lambda line: line.product_id == self.cable)
        quote._int_apply(self.buyer, {"remove_%s" % cable.id: "1"})
        self.assertEqual(quote.line_ids, battery)

    def test_a_typed_price_below_map_stays_when_the_basis_changes(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.cable.id)})
        battery = quote.line_ids.filtered(lambda line: line.product_id == self.battery)
        cable = quote.line_ids.filtered(lambda line: line.product_id == self.cable)
        self.assertEqual(battery.unit_price, 150.0)
        self.assertEqual(cable.unit_price, 30.0)
        self.assertEqual(battery._int_margin_label(), "33%")
        quote._int_apply(self.buyer, {
            "price_basis": "msrp",
            "qty_%s" % battery.id: "1",
            "price_%s" % battery.id: "120",
            "qty_%s" % cable.id: "2",
            "price_%s" % cable.id: "30",
        })
        self.assertEqual(quote.price_basis, "msrp")
        self.assertEqual(battery.unit_price, 120.0)
        self.assertTrue(battery.price_manual)
        self.assertTrue(battery.below_map)
        self.assertEqual(cable.quantity, 2.0)
        self.assertEqual(cable.unit_price, 40.0)
        self.assertFalse(cable.price_manual)
        self.assertFalse(cable.below_map)
        self.assertAlmostEqual(battery.dealer_cost, 100.0)
        self.assertAlmostEqual(quote.margin_amount, 60.0)
        quote._int_apply(self.buyer, {"qty_%s" % battery.id: "0"})
        self.assertFalse(quote.line_ids.filtered(lambda line: line.product_id == self.battery))

    def test_a_custom_line_has_no_wholesale(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {
            "intent": "custom",
            "custom_description": "Install the inverter",
            "custom_quantity": "2",
            "custom_price": "75",
            "notes": "Call first",
            "customer_name": "Pat Retail",
        })
        line = quote.line_ids
        self.assertEqual(line.line_type, "custom")
        self.assertFalse(line.product_id)
        self.assertEqual(line.dealer_cost, 0.0)
        self.assertFalse(line.below_map)
        self.assertEqual(line.price_subtotal, 150.0)
        self.assertEqual(quote.notes, "Call first")
        self.assertEqual(quote.margin_amount, 0.0)
        with self.assertRaises(UserError):
            quote._int_apply(self.buyer, {"intent": "custom", "custom_description": "  "})

    def test_only_the_owner_changes_the_company_default(self):
        first = self._quote()
        self.assertEqual(first.price_basis, "map")
        with self.assertRaises(UserError):
            self.env["res.partner"]._int_set_quote_basis(self.buyer, "msrp")
        with self.assertRaises(AccessError):
            self.dealer.with_user(self.owner).write({"int_quote_price_basis": "msrp"})
        with self.assertRaises(AccessError):
            self.dealer.with_user(self.stranger).write({"int_quote_price_basis": "msrp"})
        self.env["res.partner"]._int_set_quote_basis(self.owner, "msrp")
        self.assertEqual(self.dealer.int_quote_price_basis, "msrp")
        self.assertEqual(first.price_basis, "map")
        second = self._quote(self.owner, "Next job")
        self.assertEqual(second.price_basis, "msrp")
        second._int_apply(self.owner, {"add_product": "1", "product_id": str(self.battery.id)})
        self.assertEqual(second.line_ids.unit_price, 200.0)

    def test_another_dealer_cannot_see_or_change_the_quote(self):
        quote = self._quote()
        self.assertFalse(self.Quote._int_for_user(self.stranger, self.company, quote.id))
        self.assertFalse(self.Quote._int_for_user(self.viewer, self.company, quote.id))
        self.assertEqual(self.Quote._int_for_user(self.buyer, self.company, quote.id), quote)
        with self.assertRaises(AccessError):
            self.Quote.with_user(self.viewer).search([("id", "=", quote.id)])
        with self.assertRaises(AccessError):
            self.Quote.with_user(self.stranger).search([("id", "=", quote.id)])
        with self.assertRaises(UserError):
            quote._int_apply(self.stranger, {"customer_name": "Stolen", "notes": "nope"})
        self.assertEqual(quote.customer_name, "Pat Retail")

    def test_the_address_has_to_be_one_of_the_dealers_customers(self):
        quote = self._quote()
        address = self.env["res.partner"].create({
            "name": "Pat Shop",
            "parent_id": self.dealer.id,
            "type": "delivery",
            "int_address_category": "customer",
        })
        other = self.env["res.partner"].create({
            "name": "Not Theirs",
            "parent_id": self.other.id,
            "type": "delivery",
            "int_address_category": "customer",
        })
        quote._int_apply(self.buyer, {"customer_address_id": str(address.id), "customer_name": "Pat Retail"})
        self.assertEqual(quote.customer_address_id, address)
        quote._int_apply(self.buyer, {"customer_address_id": str(other.id), "customer_name": "Pat Retail"})
        self.assertFalse(quote.customer_address_id)
        with self.assertRaises(UserError):
            quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.hidden.id)})

    def test_prices_swapped_on_the_page_by_a_basis_switch_stay_automatic(self):
        # The editor swaps the prices live when MAP/MSRP is switched, then posts them.
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.cable.id)})
        cable = quote.line_ids
        quote._int_apply(self.buyer, {"price_basis": "msrp", "price_%s" % cable.id: "40"})
        self.assertEqual(cable.unit_price, 40.0)
        self.assertFalse(cable.price_manual)
        quote._int_apply(self.buyer, {"price_basis": "map", "price_%s" % cable.id: "30"})
        self.assertEqual(cable.unit_price, 30.0)
        self.assertFalse(cable.price_manual)
        # A typed price still sticks through a switch.
        quote._int_apply(self.buyer, {"price_%s" % cable.id: "33"})
        self.assertTrue(cable.price_manual)
        quote._int_apply(self.buyer, {"price_basis": "msrp", "price_%s" % cable.id: "33"})
        self.assertEqual(cable.unit_price, 33.0)
        self.assertTrue(cable.price_manual)

    def test_the_editor_changes_the_percent_and_reprices_automatic_lines(self):
        self.dealer.int_quote_discount = 20.0
        quote = self._quote()
        self.assertEqual(quote.price_basis, "map")
        self.assertEqual(quote._int_discount_input(), "20")
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.cable.id)})
        battery = quote.line_ids.filtered(lambda line: line.product_id == self.battery)
        cable = quote.line_ids - battery
        quote._int_apply(self.buyer, {"price_%s" % cable.id: "35"})
        self.assertTrue(cable.price_manual)
        # % off MSRP with nothing typed takes the Quote Settings percent.
        quote._int_apply(self.buyer, {"price_basis": "discount", "price_%s" % battery.id: "150", "price_%s" % cable.id: "35"})
        self.assertEqual(quote.discount_percent, 20.0)
        self.assertEqual(battery.unit_price, 160.0)
        self.assertFalse(battery.price_manual)
        self.assertEqual(cable.unit_price, 35.0)
        # A new percent reprices the automatic line, even when the page posts the old price.
        quote._int_apply(self.buyer, {"price_basis": "discount", "quote_discount": "10", "price_%s" % battery.id: "160"})
        self.assertEqual(quote.discount_percent, 10.0)
        self.assertEqual(battery.unit_price, 180.0)
        self.assertFalse(battery.price_manual)
        self.assertEqual(cable.unit_price, 35.0)
        self.assertTrue(cable.price_manual)
        # The page swaps the price live and posts it: still automatic.
        quote._int_apply(self.buyer, {"price_basis": "discount", "quote_discount": "25", "price_%s" % battery.id: "150"})
        self.assertEqual(battery.unit_price, 150.0)
        self.assertFalse(battery.price_manual)
        # Back to MSRP; the percent is kept for the next switch.
        quote._int_apply(self.buyer, {"price_basis": "msrp", "quote_discount": "99", "price_%s" % battery.id: "200"})
        self.assertEqual(battery.unit_price, 200.0)
        self.assertEqual(quote.discount_percent, 25.0)
        with self.assertRaises(UserError):
            quote._int_apply(self.buyer, {"price_basis": "discount", "quote_discount": "150"})

    def test_the_bin_posts_one_to_remove_and_zero_to_keep(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.cable.id)})
        line = quote.line_ids
        quote._int_apply(self.buyer, {"remove_%s" % line.id: "0"})
        self.assertTrue(line.exists())
        quote._int_apply(self.buyer, {"remove_%s" % line.id: "1"})
        self.assertFalse(line.exists())

    def test_the_pdf_is_the_dealers_and_never_shows_wholesale_or_our_company(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        line = quote.line_ids
        self.assertAlmostEqual(line.dealer_cost, 100.0)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "int_sale_customizations.action_report_int_dealer_quote", quote.ids,
        )[0].decode()
        self.assertIn("Quote Dealer", html)
        self.assertIn(quote.name, html)
        self.assertIn("Pat Retail", html)
        self.assertIn("INT-QTE-BAT", html)
        self.assertIn("150.00", html)
        self.assertIn("MSRP", html)
        self.assertIn("YOUR PRICE", html)
        # No boxes: every table opts out of Bootstrap's cell borders.
        self.assertEqual(html.count("<table"), html.count('<table class="table-borderless"'))
        # The dealer's cost and margin, and RV Solar's company, are not on it.
        self.assertNotIn("100.00", html)
        self.assertNotIn("Wholesale", html)
        self.assertNotIn("Margin", html)
        self.assertNotIn("Before any sales tax", html)
        self.assertNotIn(self.company.name, html)
        self.assertEqual(quote._get_report_base_filename(), "Quote %s" % quote.name)

    def test_the_internal_memo_saves_and_never_reaches_the_pdf(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {
            "notes": "Thanks for the visit",
            "internal_memo": "  Call Pat after the 15th\r\nAsk about the second rig  ",
        })
        self.assertEqual(quote.internal_memo, "Call Pat after the 15th\nAsk about the second rig")
        self.assertEqual(quote.notes, "Thanks for the visit")
        # A save without the field leaves it alone.
        quote._int_apply(self.buyer, {"notes": "Thanks again"})
        self.assertEqual(quote.internal_memo, "Call Pat after the 15th\nAsk about the second rig")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "int_sale_customizations.action_report_int_dealer_quote", quote.ids,
        )[0].decode()
        self.assertIn("Thanks again", html)
        self.assertNotIn("Call Pat", html)
        self.assertNotIn("Internal Memo", html)

    def test_a_discount_is_a_percent_off_msrp_and_the_quote_keeps_it(self):
        Partner = self.env["res.partner"]
        Partner._int_set_quote_settings(self.owner, {"price_basis": "discount", "quote_discount": "10"})
        self.assertEqual(self.dealer.int_quote_price_basis, "discount")
        self.assertEqual(self.dealer.int_quote_discount, 10.0)
        quote = self._quote()
        self.assertEqual(quote.price_basis, "discount")
        self.assertEqual(quote.discount_percent, 10.0)
        self.assertEqual(quote._int_basis_label(), "10% off MSRP")
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        line = quote.line_ids
        self.assertEqual(line.unit_price, 180.0)
        self.assertFalse(quote._int_prices_are_msrp())
        # Saving the quote with a fee description filled in does not add the fee.
        quote._int_apply(self.buyer, {"custom_description": "Install", "custom_price": "40", "notes": "Hi"})
        self.assertEqual(quote.line_ids, line)
        self.assertEqual(quote.notes, "Hi")
        Partner._int_set_quote_settings(self.owner, {"quote_discount": "25"})
        self.assertEqual(quote.discount_percent, 10.0)
        self.assertEqual(line.unit_price, 180.0)
        msrp = self.Quote.with_user(self.buyer)._int_create(self.buyer, self.company, "List", basis="msrp")
        msrp._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        self.assertTrue(msrp._int_prices_are_msrp())
        html = self.env["ir.actions.report"]._render_qweb_html(
            "int_sale_customizations.action_report_int_dealer_quote", msrp.ids,
        )[0].decode()
        self.assertNotIn("YOUR PRICE", html)
        self.assertIn("MSRP", html)
        with self.assertRaises(UserError):
            Partner._int_set_quote_settings(self.owner, {"quote_discount": "150"})

    def test_new_quote_takes_the_typed_discount(self):
        Partner = self.env["res.partner"]
        Partner._int_set_quote_settings(self.owner, {"price_basis": "discount", "quote_discount": "10"})
        create = self.Quote.with_user(self.buyer)._int_create
        typed = create(self.buyer, self.company, "Typed", basis="discount", discount="15")
        self.assertEqual(typed.discount_percent, 15.0)
        self.assertEqual(self.dealer.int_quote_discount, 10.0)
        blank = create(self.buyer, self.company, "Blank", basis="discount", discount="")
        self.assertEqual(blank.discount_percent, 10.0)
        at_map = create(self.buyer, self.company, "Map", basis="map", discount="15")
        self.assertEqual(at_map.discount_percent, 0.0)
        with self.assertRaises(UserError):
            create(self.buyer, self.company, "Bad", basis="discount", discount="150")

    def test_a_new_quote_can_start_at_msrp_without_changing_the_default(self):
        quote = self.Quote.with_user(self.buyer)._int_create(self.buyer, self.company, "Walk-in", basis="msrp")
        self.assertEqual(quote.price_basis, "msrp")
        self.assertEqual(self.dealer.int_quote_price_basis, "map")
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        self.assertEqual(quote.line_ids.unit_price, 200.0)

    def test_quote_settings_are_the_owners_and_check_the_colour(self):
        Partner = self.env["res.partner"]
        with self.assertRaises(UserError):
            Partner._int_set_quote_settings(self.buyer, {"quote_accent": "#1f7a4d"})
        with self.assertRaises(UserError):
            Partner._int_set_quote_settings(self.owner, {"quote_accent": "custom", "quote_accent_custom": "green"})
        with self.assertRaises(AccessError):
            self.dealer.with_user(self.owner).write({"int_quote_accent": "#1f7a4d"})
        Partner._int_set_quote_settings(self.owner, {
            "price_basis": "msrp",
            "quote_accent": "custom",
            "quote_accent_custom": "#1F7A4D",
            "quote_subheading": "  Solar   and batteries ",
            "quote_footer": "Thank you.",
        }, logo=("logo.png", PNG))
        self.assertEqual(self.dealer.int_quote_price_basis, "msrp")
        self.assertEqual(self.dealer.int_quote_accent, "#1f7a4d")
        self.assertEqual(self.dealer.int_quote_subheading, "Solar and batteries")
        self.assertEqual(self.dealer.int_quote_footer, "Thank you.")
        self.assertTrue(self.dealer.image_1920)
        # A colour too light to read as text is darkened for text only.
        self.assertEqual(int_readable_accent("#1f2433"), "#1f2433")
        light = int_readable_accent("#ffee00")
        self.assertNotEqual(light, "#ffee00")

    def test_the_pdf_prints_the_dealers_settings(self):
        self.env["res.partner"]._int_set_quote_settings(self.owner, {
            "quote_accent": "#c2410c",
            "quote_subheading": "Solar and batteries",
            "quote_footer": "Licence 12345. Thank you.",
        })
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        quote._int_add_custom("Install", 1, 50)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "int_sale_customizations.action_report_int_dealer_quote", quote.ids,
        )[0].decode()
        self.assertIn("#c2410c", html)
        self.assertIn("Solar and batteries", html)
        self.assertIn("Licence 12345. Thank you.", html)
        self.assertIn("Prepared by", html)
        self.assertIn("Labor and charges", html)
        self.assertIn("150.00", html)
        self.assertIn("MSRP", html)
        self.assertIn("YOUR PRICE", html)
        self.assertNotIn("You save", html)
        self.assertIn("LABOR AND OTHER CHARGES", html)
        self.assertNotIn("Before any sales tax", html)
        # No boxes: every table opts out of Bootstrap's cell borders.
        self.assertEqual(html.count("<table"), html.count('<table class="table-borderless"'))
        self.assertNotIn("Wholesale", html)
        self.assertNotIn(self.company.name, html)

    def test_quote_pages_use_the_new_labels_and_guide(self):
        arch = "".join(
            self.env.ref(xmlid).get_combined_arch() for xmlid in (
                "int_sale_customizations.portal_customer_quote_tutorial",
                "portal.portal_layout",
                "int_sale_customizations.portal_customer_quotes",
                "int_sale_customizations.portal_customer_quote",
                "int_sale_customizations.portal_customer_quote_settings",
            )
        )
        for text in ("Quote User Guide", "Start Quote", "Add to Quote", "What to show on your quotes",
                     "they won't receive anything from RV Solar"):
            self.assertIn(text, arch)
        for text in ("Quick start", "New Quote", "Add fee"):
            self.assertNotIn(text, arch)

    def test_the_pdf_shows_only_the_details_the_owner_picked(self):
        self.dealer.write({
            "street": "12 Dealer Way", "phone": "555-0142", "email": "dealer-show@example.com",
            "website": "https://dealer-show.example.com",
        })
        Partner = self.env["res.partner"]
        quote = self._quote()

        def html():
            return self.env["ir.actions.report"]._render_qweb_html(
                "int_sale_customizations.action_report_int_dealer_quote", quote.ids,
            )[0].decode()

        shown = html()
        for text in ("12 Dealer Way", "555-0142", "dealer-show@example.com", "dealer-show.example.com", "Prepared by"):
            self.assertIn(text, shown)
        # Only the ticked boxes are posted; the form marks that it carried them.
        Partner._int_set_quote_settings(self.owner, {"quote_show_form": "1", "quote_show_phone": "1"})
        self.assertFalse(self.dealer.int_quote_show_email)
        hidden = html()
        self.assertIn("555-0142", hidden)
        for text in ("12 Dealer Way", "dealer-show@example.com", "dealer-show.example.com", "Prepared by"):
            self.assertNotIn(text, hidden)
        # A save from elsewhere (no marker) leaves them as they are.
        Partner._int_set_quote_settings(self.owner, {"quote_footer": "Thanks"})
        self.assertTrue(self.dealer.int_quote_show_phone)
        self.assertFalse(self.dealer.int_quote_show_address)

    def test_a_sales_order_quote_uses_the_quote_layout(self):
        ship = self.env["res.partner"].create({
            "name": "Job Site",
            "parent_id": self.dealer.id,
            "type": "delivery",
            "street": "9 Dock Street",
            "city": "Austin",
            "zip": "78701",
        })
        order = self.env["sale.order"].create({
            "partner_id": self.dealer.id,
            "partner_shipping_id": ship.id,
            "company_id": self.company.id,
            "client_order_ref": "PO-900",
            "note": "Ship the pallet.",
            "order_line": [
                Command.create({"display_type": "line_section", "name": "Batteries"}),
                Command.create({
                    "product_id": self.battery.id,
                    "product_uom_qty": 2,
                    "price_unit": 100,
                }),
                Command.create({"display_type": "line_note", "name": "Handle with care."}),
            ],
        })
        product_line = order.order_line.filtered(lambda line: line.product_id == self.battery)
        product_line.discount = 10
        report = self.env.ref("sale.action_report_saleorder")
        paper = self.env.ref("int_sale_customizations.paperformat_int_dealer_quote")
        self.assertEqual(report.report_name, "int_sale_customizations.report_saleorder_quote")
        self.assertEqual(report.paperformat_id, paper)
        proforma_report = self.env.ref("sale.action_report_pro_forma_invoice")
        self.assertEqual(
            proforma_report.report_name,
            "int_sale_customizations.report_saleorder_pro_forma_quote",
        )
        self.assertEqual(proforma_report.paperformat_id, paper)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "sale.action_report_saleorder", order.ids,
        )[0].decode()
        self.assertIn("QUOTE", html)
        self.assertNotIn("ORDER", html)
        self.assertIn(order.name, html)
        self.assertIn(self.company.name.replace("&", "&amp;"), html)
        self.assertIn(self.dealer.name, html)
        self.assertIn("PREPARED FOR", html)
        self.assertIn("FROM", html)
        self.assertIn("PO-900", html)
        self.assertIn("Batteries", html)
        self.assertIn("Handle with care.", html)
        self.assertIn("Ship the pallet.", html)
        self.assertIn("SHIP TO", html)
        self.assertIn("9 Dock Street", html)
        self.assertIn("INT-QTE-BAT", html)
        self.assertIn("100.00", html)
        self.assertIn("DISC", html)
        self.assertNotIn("Before any sales tax", html)
        self.assertNotIn("Quotation #", html)
        self.assertNotIn("Unit Price", html)
        self.assertNotIn("Wholesale", html)
        self.assertEqual(html.count("<table"), html.count('<table class="table-borderless"'))
        proforma = self.env["ir.actions.report"]._render_qweb_html(
            "sale.action_report_pro_forma_invoice", order.ids,
        )[0].decode()
        self.assertIn("PRO-FORMA", proforma)
        self.assertNotIn("Before any sales tax", proforma)
        order.state = "sale"
        confirmed = self.env["ir.actions.report"]._render_qweb_html(
            "sale.action_report_saleorder", order.ids,
        )[0].decode()
        self.assertIn("ORDER", confirmed)
        self.assertNotIn("QUOTE", confirmed)

    def test_map_shows_savings_and_a_taxable_fee_adds_its_percent(self):
        quote = self._quote()
        quote._int_apply(self.buyer, {"add_product": "1", "product_id": str(self.battery.id)})
        line = quote.line_ids
        self.assertTrue(line._int_show_savings())
        self.assertEqual(line.savings_amount, 50.0)
        self.assertEqual(quote.savings_amount, 50.0)
        quote.price_basis = "msrp"
        line.unit_price = 200.0
        self.assertFalse(line._int_show_savings())
        quote.price_basis = "map"
        line.unit_price = 150.0
        quote._int_add_custom("Install", 2, 40, taxable=True, tax_percent=10)
        fee = quote._int_fee_lines()
        self.assertEqual(fee.tax_amount, 8.0)
        self.assertEqual(fee._int_tax_label(), "Taxable · 10%")
        self.assertEqual(quote.amount_untaxed, 230.0)
        self.assertEqual(quote.amount_tax, 8.0)
        self.assertEqual(quote.amount_total, 238.0)
        quote._int_apply(self.buyer, {"taxable_%s" % fee.id: "0", "tax_%s" % fee.id: "10"})
        self.assertFalse(fee.taxable)
        self.assertEqual(fee.tax_amount, 0.0)
        self.assertEqual(quote._int_product_lines(), line)
        self.buyer._int_finish_quote_tutorial()
        self.assertTrue(self.buyer.int_quote_tutorial_done)
        with self.assertRaises(AccessError):
            self.buyer.with_user(self.viewer)._int_finish_quote_tutorial()


@tagged("post_install", "-at_install")
class TestDealerQuotePages(HttpCase):
    """The pages render for the roles that use them, so a template error fails the build."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("website.default_website").company_id
        cls.dealer = cls.env["res.partner"].create({"name": "Page Quote Dealer", "is_company": True})
        cls.owner = cls._portal("Page Owner", "page-quote-owner@example.com", "owner")
        cls.buyer = cls._portal("Page Buyer", "page-quote-buyer@example.com", "buyer")
        template = cls.env["product.template"].create({
            "name": "Page Quote Panel",
            "type": "consu",
            "list_price": 120,
            "map_price": 100,
            "sale_ok": True,
        })
        template.product_variant_id.default_code = "INT-PAGE-PNL"
        cls.quote = cls.env["int.dealer.quote"].with_user(cls.buyer)._int_create(
            cls.buyer, cls.company, "Robin Customer", email="robin@example.com",
        )
        cls.quote._int_add_product(template.product_variant_id)
        cls.quote._int_add_custom("Install", 1, 75)

    @classmethod
    def _portal(cls, name, login, role):
        partner = cls.env["res.partner"].create({"name": name, "parent_id": cls.dealer.id, "email": login})
        partner.sudo().write({"int_portal_role": role})
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": name,
            "login": login,
            "password": login,
            "email": login,
            "partner_id": partner.id,
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })

    def test_editor_list_and_pdf_render_without_dealer_numbers_showing(self):
        self.authenticate(self.buyer.login, self.buyer.login)
        listing = self.url_open("/my/customer-quotes")
        self.assertEqual(listing.status_code, 200)
        self.assertIn(self.quote.name, listing.text)
        self.assertNotIn('href="/my/customer-quotes/settings"', listing.text)
        # Delete asks in the site's dialog, not the browser's confirm().
        self.assertIn("js-int-quote-delete-dialog", listing.text)
        self.assertIn("js-int-quote-delete-form", listing.text)
        self.assertNotIn("confirm(", listing.text.split("<main", 1)[-1].split("</main>", 1)[0])
        editor = self.url_open("/my/customer-quotes/%s" % self.quote.id)
        self.assertEqual(editor.status_code, 200)
        self.assertIn("Show My Price", editor.text)
        self.assertNotIn("Show Dealer Info", editor.text)
        self.assertIn("Never on the customer's quote.", editor.text)
        self.assertIn('name="internal_memo"', editor.text)
        self.assertIn("Only your team sees this", editor.text)
        # One settings section: the Internal Memo sits inside it, after Show My Price.
        self.assertRegex(
            editor.text,
            r'(?s)class="o_int_quote_settings".*int_quote_dealer.*class="o_int_quote_internal".*name="internal_memo".*</details>\s*</div>',
        )
        self.assertRegex(editor.text, r'<input[^>]*id="int_quote_basis_map"[^>]*checked="checked"')
        self.assertNotRegex(editor.text, r'<input[^>]*id="int_quote_basis_msrp"[^>]*checked="checked"')
        self.assertIn('name="quote_discount"', editor.text)
        self.assertIn("o_int_dealer_only", editor.text)
        self.assertIn("o_int_show_dealer", editor.text)
        self.assertIn('id="int_quote_dealer" checked="checked"', editor.text)
        self.assertIn('name="price_basis"', editor.text)
        self.assertNotIn('name="price_basis"', listing.text)
        self.assertIn('aria-label="Delete"', listing.text)
        self.assertIn("js-int-quote-save", editor.text)
        self.assertIn("Add to cart", editor.text)
        self.assertIn("js-int-quote-leave", editor.text)
        self.assertNotIn("Save Quote", editor.text)
        self.assertNotIn("fa-print", editor.text)
        self.assertNotIn("?download=1", editor.text)
        self.assertEqual(editor.text.count("js-int-quote-pdf"), 2)
        self.assertIn('class="btn btn-outline-primary d-none d-sm-inline-flex js-int-quote-pdf"', editor.text)
        self.assertIn('target="_blank"', editor.text)
        self.assertIn("Your price", editor.text)
        self.assertIn("MSRP", editor.text)
        self.assertNotIn("o_int_quote_msrp_only", editor.text)
        self.assertNotIn("Unsaved changes", editor.text)
        pdf = self.url_open("/my/customer-quotes/%s/pdf" % self.quote.id)
        self.assertEqual(pdf.status_code, 200)
        # Buyers don't get Quote Settings.
        settings = self.url_open("/my/customer-quotes/settings", allow_redirects=False)
        self.assertIn(settings.status_code, (302, 303))

    def test_owner_sees_and_saves_quote_settings(self):
        self.authenticate(self.owner.login, self.owner.login)
        page = self.url_open("/my/customer-quotes/settings")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Quote accent colour", page.text)
        self.assertIn("These settings apply to every quote your team creates.", page.text)
        self.assertNotIn("Account owner only", page.text)
        self.assertIn('value="discount"', page.text)
        self.assertIn('name="quote_discount"', page.text)
        choice = page.text.find("o_int_qs_discount_choice")
        percent = page.text.find('id="int_qs_discount"')
        self.assertLess(page.text.find('id="int_basis_msrp"'), choice)
        self.assertLess(choice, percent)
        self.assertLess(percent, page.text.find("What a new quote starts at"))
        self.assertIn(">off MSRP<", page.text)
        self.assertNotIn(">Percent off MSRP<", page.text)
        # Tiles in matched pairs: price + logo, accent + what to show, footer + subheading.
        self.assertIn("o_int_qs_tiles", page.text)
        order = [page.text.find(t) for t in (
            "Default customer price", 'for="int_qs_logo"', "Quote accent colour",
            "What to show on your quotes", 'for="int_qs_footer"', 'for="int_qs_sub"')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)
        # Footer and subheading carry no hint.
        self.assertNotIn("Your terms, licence number", page.text)
        self.assertNotIn("The short line under your company name", page.text)
        self.assertIn("js-int-qs-grid", page.text)
        self.assertIn('name="quote_accent_custom"', page.text)
        self.assertIn('name="logo"', page.text)
        self.assertIn('name="quote_subheading"', page.text)
        saved = self.url_open("/my/customer-quotes/settings", data={
            "csrf_token": http.Request.csrf_token(self),
            "price_basis": "msrp",
            "quote_accent": "#0054a8",
            "quote_subheading": "Mobile power",
            "quote_footer": "Thanks!",
        }, files={"logo": ("logo.png", PNG, "image/png")})
        self.assertEqual(saved.status_code, 200)
        # The saved note sits beside the Save button; the page warns before leaving unsaved.
        self.assertIn("Quote settings saved.", saved.text)
        self.assertIn("js-int-qs-save", saved.text)
        self.assertIn("js-int-qs-leave", saved.text)
        self.assertNotIn("Quote settings saved.", page.text)
        self.dealer.invalidate_recordset()
        self.assertEqual(self.dealer.int_quote_accent, "#0054a8")
        self.assertEqual(self.dealer.int_quote_subheading, "Mobile power")
        self.assertTrue(self.dealer.image_1920)

    def test_delete_removes_the_quote(self):
        self.authenticate(self.buyer.login, self.buyer.login)
        gone = self.url_open("/my/customer-quotes/%s/delete" % self.quote.id, data={
            "csrf_token": http.Request.csrf_token(self),
        })
        self.assertEqual(gone.status_code, 200)
        self.assertNotIn(self.quote.name, gone.text)
        self.assertFalse(self.quote.exists())

    def test_add_to_cart_adds_products_and_asks_before_replacing(self):
        self.authenticate(self.buyer.login, self.buyer.login)
        product = self.quote._int_product_lines().product_id
        product.product_tmpl_id.is_published = True
        added = self.url_open("/my/customer-quotes/%s/cart" % self.quote.id, data={
            "csrf_token": http.Request.csrf_token(self),
            "mode": "combine",
        }, allow_redirects=False)
        self.assertIn(added.status_code, (302, 303))
        self.assertIn("/shop/cart", added.headers.get("Location") or "")
        self.env.invalidate_all()
        cart = self.env["sale.order"].search([
            ("partner_id", "child_of", self.dealer.id),
            ("state", "=", "draft"),
            ("order_line.product_id", "=", product.id),
        ], order="id desc", limit=1)
        self.assertTrue(cart)
        self.assertIn(product, cart.order_line.product_id)
        self.assertNotIn("Install", cart.order_line.mapped("name"))
        again = self.url_open("/my/customer-quotes/%s/cart" % self.quote.id, data={
            "csrf_token": http.Request.csrf_token(self),
        }, allow_redirects=False)
        self.assertIn(again.status_code, (302, 303))
        self.assertIn("cart=choose", again.headers.get("Location") or "")
