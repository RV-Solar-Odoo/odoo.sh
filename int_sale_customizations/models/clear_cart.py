from odoo import models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _int_clear_cart(self):
        """Clear Cart on the cart page (SPEC decision 83): remove every line from a cart that's
        still a quotation. Returns how many lines were removed."""
        self.ensure_one()
        if self.state != "draft" or not self.order_line:
            return 0
        count = len(self.order_line)
        self.order_line.unlink()
        return count
