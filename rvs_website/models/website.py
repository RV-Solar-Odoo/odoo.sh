from odoo import api, models


class Website(models.Model):
    _inherit = "website"

    @api.model
    def rvs_publish_legal_pages(self):
        """Publish /privacy and /terms on the RV Solar website.

        The site already has a stock page at /terms. That page is rewritten
        in place so the address stays /terms. /privacy is created if it is
        missing.
        """
        website = self.env["website"].sudo().search(
            [("domain", "ilike", "rvsolarandbattery.com")], limit=1
        )
        if not website:
            website = self.env.ref("website.default_website", raise_if_not_found=False)
        if not website:
            return

        pages = (
            ("/privacy", "rvs_website.privacy_policy"),
            ("/terms", "rvs_website.terms_of_service"),
        )
        Page = self.env["website.page"].sudo().with_context(active_test=False)
        for url, xmlid in pages:
            source = self.env.ref(xmlid)
            page = Page.search([
                ("url", "=", url),
                ("website_id", "=", website.id),
            ], limit=1)
            if not page:
                page = Page.search([
                    ("url", "=", url),
                    ("website_id", "=", False),
                ], limit=1)
            if page:
                page.view_id.write({
                    "name": source.name,
                    "arch": source.arch,
                })
                page.write({
                    "is_published": True,
                    "website_indexed": True,
                })
                continue
            Page.create({
                "url": url,
                "view_id": source.id,
                "website_id": website.id,
                "is_published": True,
                "website_indexed": True,
                "track": True,
            })
