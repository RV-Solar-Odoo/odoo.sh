from odoo.http import request, route

from odoo.addons.portal.controllers.portal import CustomerPortal

# My Portal's own address, matching its name. Odoo's /my and /my/home still work and
# forward here, so links in emails, menus and bookmarks keep working.
MY_PORTAL_URL = "/my-portal"


class MyPortalHome(CustomerPortal):

    @route(["/my", "/my/home"], type="http", auth="user", website=True)
    def home(self, **kw):
        query = request.httprequest.query_string.decode()
        return request.redirect(f"{MY_PORTAL_URL}?{query}" if query else MY_PORTAL_URL)

    @route(MY_PORTAL_URL, type="http", auth="user", website=True, sitemap=False)
    def int_my_portal(self, **kw):
        return super().home(**kw)
