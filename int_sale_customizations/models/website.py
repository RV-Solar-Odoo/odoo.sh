import json

from odoo import models


class Website(models.Model):
    _inherit = "website"

    def _int_can_add_saved_order(self):
        """Add to Saved Order shows for a dealer login that may edit saved orders (Owner, Buyer)."""
        self.ensure_one()
        return self._int_is_dealer_visitor() and self.env.user.int_portal_can("pin_orders")

    def _int_saved_order_variants(self, template):
        """[[variant id, name], ...] as JSON for a shop card whose product has several variants,
        so the Add to Saved Order dialog can offer a choice. False for a single variant."""
        self.ensure_one()
        variants = template.product_variant_ids.filtered(lambda variant: variant.sale_ok)
        if len(variants) < 2:
            return False
        return json.dumps([
            [variant.id, variant.product_template_attribute_value_ids._get_combination_name() or variant.display_name]
            for variant in variants
        ])

    def _int_saved_orders(self):
        """The signed-in dealer's saved orders on this website's company, newest first."""
        self.ensure_one()
        company = self.company_id or self.env.company
        return self.env["int.favorite.order"]._int_for_user(self.env.user, company)
