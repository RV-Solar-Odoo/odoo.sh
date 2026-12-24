from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons.int_contacts_customizations.models.contact_tags import (
    DEALER_TAG,
    EMPLOYEE_TAG,
    RETAIL_TAG,
    VENDOR_TAG,
)


@tagged("post_install", "-at_install")
class TestContactNewOrder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.dealer = Partner.create({"name": "New Order Dealer", "is_company": True})
        cls.dealer._int_link_tags([DEALER_TAG])
        cls.buyer = Partner.create({"name": "New Order Buyer", "parent_id": cls.dealer.id})
        cls.retail = Partner.create({"name": "New Order Retail"})
        cls.retail._int_link_tags([RETAIL_TAG])
        cls.product = cls.env["product.product"].create({
            "name": "New order service",
            "type": "service",
            "list_price": 10,
        })

    def _form(self, action):
        return Form(self.env["sale.order"].with_context(action["context"]))

    def test_new_quote_from_a_dealer_keeps_the_wholesale_customer(self):
        form = self._form(self.dealer.action_int_new_quote())
        self.assertEqual(form.partner_id, self.dealer)
        self.assertEqual(form.int_customer_segment, "wholesale")
        self.assertEqual(form.partner_invoice_id, self.dealer)

    def test_a_person_becomes_company_then_contact(self):
        form = self._form(self.buyer.action_int_new_quote())
        self.assertEqual(form.partner_id, self.dealer)
        self.assertEqual(form.int_contact_id, self.buyer)
        self.assertEqual(form.int_customer_segment, "wholesale")
        with form.order_line.new() as line:
            line.product_id = self.product
        order = form.save()
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.int_contact_id, self.buyer)

    def test_the_sales_button_new_keeps_the_customer(self):
        # sale.act_res_partner_2_sale_order opens with {'default_partner_id': active_id}.
        form = Form(self.env["sale.order"].with_context(default_partner_id=self.dealer.id))
        self.assertEqual(form.partner_id, self.dealer)
        form = Form(self.env["sale.order"].with_context(default_partner_id=self.retail.id))
        self.assertEqual(form.partner_id, self.retail)
        self.assertEqual(form.int_customer_segment, "retail")
        self.assertFalse(form.int_contact_id)

    def test_new_sales_order_confirms_when_saved_with_lines(self):
        form = self._form(self.retail.action_int_new_sales_order())
        with form.order_line.new() as line:
            line.product_id = self.product
        order = form.save()
        self.assertEqual(order.state, "sale")

    def test_new_sales_order_saved_empty_stays_a_quote(self):
        order = self._form(self.retail.action_int_new_sales_order()).save()
        self.assertEqual(order.state, "draft")

    def test_contact_is_cleared_when_the_customer_changes(self):
        order = self.env["sale.order"].create({
            "partner_id": self.dealer.id,
            "int_contact_id": self.buyer.id,
            "order_line": [Command.create({"product_id": self.product.id})],
        })
        order.partner_id = self.retail
        self.assertFalse(order.int_contact_id)

    def test_buttons_hide_on_vendors_and_employees(self):
        vendor = self.env["res.partner"].create({"name": "New Order Vendor", "is_company": True})
        vendor._int_link_tags([VENDOR_TAG])
        employee = self.env["res.partner"].create({"name": "New Order Employee"})
        employee._int_link_tags([EMPLOYEE_TAG])
        untagged = self.env["res.partner"].create({"name": "New Order Untagged"})
        self.assertFalse(vendor.int_can_start_sale)
        self.assertFalse(employee.int_can_start_sale)
        self.assertTrue(untagged.int_can_start_sale)
        self.assertTrue(self.dealer.int_can_start_sale)
        self.assertTrue(self.buyer.int_can_start_sale)
        vendor._int_link_tags([RETAIL_TAG])
        vendor.invalidate_recordset(["int_can_start_sale"])
        self.assertTrue(vendor.int_can_start_sale)
