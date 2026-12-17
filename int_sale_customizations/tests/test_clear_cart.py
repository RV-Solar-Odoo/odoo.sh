from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestClearCart(TransactionCase):
    """SPEC decision 83: Clear Cart removes every line from a cart that's still a quotation."""

    def test_clears_a_cart_but_not_a_confirmed_order(self):
        partner = self.env["res.partner"].create({"name": "Clear Cart Co"})
        products = self.env["product.product"].create([
            {"name": "Clear Cart A", "list_price": 10.0},
            {"name": "Clear Cart B", "list_price": 20.0},
        ])
        cart = self.env["sale.order"].create({
            "partner_id": partner.id,
            "order_line": [Command.create({"product_id": p.id, "product_uom_qty": 2}) for p in products],
        })
        self.assertEqual(cart._int_clear_cart(), 2)
        self.assertFalse(cart.order_line)
        self.assertEqual(cart.state, "draft", "The cart itself stays")
        self.assertEqual(cart._int_clear_cart(), 0)

        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "order_line": [Command.create({"product_id": products[0].id})],
        })
        order.action_confirm()
        self.assertEqual(order._int_clear_cart(), 0)
        self.assertTrue(order.order_line)
