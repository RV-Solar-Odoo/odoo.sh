from odoo import http
from odoo.http import request
from odoo.addons.account.controllers.terms import TermsController


class RvsLegalPages(TermsController):
    @http.route()
    def terms_conditions(self, **kwargs):
        # /terms is the accounting terms page. Replace it with the site terms.
        return request.render("rvs_website.terms_of_service")

    @http.route("/privacy", type="http", auth="public", website=True, sitemap=False)
    def privacy(self, **kwargs):
        return request.render("rvs_website.privacy_policy")
