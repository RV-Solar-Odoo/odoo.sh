from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_contacts_customizations.models.contact_tags import DEALER_TAG, RETAIL_TAG


@tagged("post_install", "-at_install")
class TestCustomerSegment(TransactionCase):

    def _partner(self, name, dealer=False):
        partner = self.env["res.partner"].create({"name": name, "is_company": True})
        if dealer:
            partner._int_link_tags([DEALER_TAG])
        return partner

    def test_the_tab_follows_the_customer(self):
        retail = self._partner("Segment Retail")
        dealer = self._partner("Segment Dealer", dealer=True)
        retail_order = self.env["sale.order"].create({"partner_id": retail.id})
        dealer_order = self.env["sale.order"].create({"partner_id": dealer.id})
        self.assertEqual(retail_order.int_customer_segment, "retail")
        self.assertEqual(dealer_order.int_customer_segment, "wholesale")
        self.assertIn(RETAIL_TAG, retail.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, dealer.category_id.mapped("name"))
        self.assertEqual(retail.customer_rank, 1)

    def test_switching_tabs_clears_a_customer_from_the_other_list(self):
        dealer = self._partner("Switch Dealer", dealer=True)
        order = self.env["sale.order"].create({"partner_id": dealer.id})
        self.assertEqual(order.int_customer_segment, "wholesale")
        order.int_customer_segment = "retail"
        order._onchange_int_customer_segment()
        self.assertFalse(order.partner_id)

    def test_confirm_tags_a_customer_who_was_added_later(self):
        first = self.env["res.partner"].create({"name": "Confirm First", "is_company": True})
        later = self.env["res.partner"].create({"name": "Confirm Later", "is_company": True})
        product = self.env["product.product"].create({
            "name": "Segment service",
            "type": "service",
            "list_price": 1,
        })
        order = self.env["sale.order"].create({
            "partner_id": first.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 1,
            })],
        })
        order.write({"partner_id": later.id})
        self.assertIn(RETAIL_TAG, later.category_id.mapped("name"))
        later.write({"category_id": [Command.clear()]})
        later.sudo().write({"customer_rank": 0})
        order.action_confirm()
        self.assertIn(RETAIL_TAG, later.category_id.mapped("name"))
        self.assertEqual(later.customer_rank, 1)

    def test_customer_lists_are_on_the_order_invoice_and_purchase_forms(self):
        order_arch = self.env.ref("int_sale_customizations.view_order_form_customer_segment").arch
        self.assertIn("int_customer_segment", order_arch)
        self.assertIn("int_sale_customer", order_arch)
        self.assertNotIn("widget=\"radio\"", order_arch)
        self.assertIn("RVSB Dealer", order_arch)
        self.assertIn("RVSB Dealer - Additional Contact", order_arch)
        self.assertIn("('type', '=', 'delivery')", order_arch)
        self.assertIn("('type', '=', 'invoice')", order_arch)
        self.assertIn("('type', 'in', ['invoice', 'delivery', 'other', 'private'])", order_arch)
        self.assertNotIn("customer_rank", order_arch)
        invoice_arch = self.env.ref("int_sale_customizations.view_move_form_partner_segment").arch
        self.assertIn("Vendor", invoice_arch)
        self.assertIn("RVSB Dealer", invoice_arch)
        purchase_arch = self.env.ref("int_sale_customizations.purchase_order_form_partner_vendor").arch
        self.assertIn("Vendor", purchase_arch)
