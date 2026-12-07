from odoo import models
from odoo.http import request


class Website(models.Model):
    _inherit = "website"

    def _int_is_dealer_visitor(self):
        """The signed-in visitor is a dealer (a dealer pricelist on their company contact).

        Dealers have no wishlist (Add to Saved Order replaces it, SPEC decision 73). Asked
        once per card and template, so the answer is kept on the request."""
        self.ensure_one()
        user = self.env.user
        if user._is_public() or not user.share:
            return False
        key = (user.id, self.id)
        cache = getattr(request, "_int_dealer_visitor", None) if request else None
        if cache is not None and key in cache:
            return cache[key]
        dealer = bool(self.env["product.template"]._int_is_dealer_contact(user.partner_id, self))
        if request:
            if cache is None:
                cache = {}
                request._int_dealer_visitor = cache
            cache[key] = dealer
        return dealer
