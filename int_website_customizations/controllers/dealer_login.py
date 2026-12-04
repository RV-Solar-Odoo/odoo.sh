from urllib.parse import urlsplit

from odoo.http import request

from odoo.addons.website.controllers.main import Website

from .my_portal import MY_PORTAL_URL


class DealerLoginRedirect(Website):
    """Approved dealers land on My Portal after signing in, not on the home page.

    Only a sign-in that would end on the home page changes. A sign-in started from
    another page (a cart, an order link in an email) still goes back to that page.
    """

    def _login_redirect(self, uid, redirect=None):
        if request.params.get("login_success") and self._int_is_home_url(redirect):
            user = request.env["res.users"].sudo().browse(uid)
            if user._int_lands_on_portal(request.website):
                redirect = MY_PORTAL_URL
        return super()._login_redirect(uid, redirect=redirect)

    def _int_is_home_url(self, redirect):
        if not redirect:
            return True
        parts = urlsplit(redirect)
        if parts.netloc and parts.netloc != request.httprequest.host:
            return False
        path = parts.path.strip("/")
        if not path:
            return True
        website = request.website
        return bool(website) and path in website.language_ids.mapped("url_code")
