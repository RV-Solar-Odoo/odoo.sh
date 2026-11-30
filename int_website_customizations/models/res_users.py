from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def _int_lands_on_portal(self, website):
        """Approved dealers (the shop's dealer pricing rule) start on My Portal after signing in."""
        self.ensure_one()
        if self._is_internal() or self._is_public():
            return False
        partner = self.partner_id
        Template = self.env["product.template"].sudo().with_context(int_pricing_partner_id=partner.id)
        return bool(Template._int_is_dealer_contact(partner, website))
