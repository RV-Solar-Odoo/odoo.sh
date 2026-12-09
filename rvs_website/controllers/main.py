from odoo import http
from odoo.http import request


class RvsLegalPages(http.Controller):
    def _rvs_legal_website(self):
        website = getattr(request, "website", None)
        if not website:
            return False
        domain = website.domain or ""
        name = website.name or ""
        return "rvsolarandbattery.com" in domain or "RV Solar" in name

    def _rvs_render_legal(self, xmlid):
        if self._rvs_legal_website():
            return request.render(xmlid)
        page = request.env["ir.http"]._serve_page()
        return page or request.not_found()

    @http.route("/privacy", type="http", auth="public", website=True, sitemap=False)
    def privacy(self, **kwargs):
        return self._rvs_render_legal("rvs_website.privacy_policy")

    @http.route("/terms", type="http", auth="public", website=True, sitemap=False)
    def terms(self, **kwargs):
        return self._rvs_render_legal("rvs_website.terms_of_service")
