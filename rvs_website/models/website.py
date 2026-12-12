from odoo import api, models


class Website(models.Model):
    _inherit = "website"

    @api.model
    def rvs_publish_legal_pages(self):
        """Publish /privacy and /terms on the RV Solar website.

        /terms already exists as Odoo's placeholder. The website editor keeps
        a separate copy of that view, so every copy is rewritten in place and
        the public address stays /terms.
        """
        website = self.env["website"].sudo().search(
            [("domain", "ilike", "rvsolarandbattery.com")], limit=1
        )
        if not website:
            website = self.env.ref("website.default_website", raise_if_not_found=False)
        if not website:
            return

        pages = (
            ("/privacy", "rvs_website.privacy_policy", []),
            ("/terms", "rvs_website.terms_of_service", [
                "Terms & Conditions",
                "Terms and Conditions",
            ]),
        )
        Page = self.env["website.page"].sudo().with_context(active_test=False)
        View = self.env["ir.ui.view"].sudo().with_context(active_test=False, no_cow=True)
        for url, xmlid, extra_names in pages:
            source = self.env.ref(xmlid)
            found = Page.search([("url", "=", url)])
            views = found.mapped("view_id")
            keys = [key for key in views.mapped("key") if key]
            if keys:
                views |= View.search([("key", "in", keys)])
            if extra_names:
                views |= self._rvs_views_with_placeholder(View, extra_names)
            views = views.filtered(lambda view: not view.inherit_id)
            if views:
                views.with_context(no_cow=True).write({
                    "name": source.name,
                    "arch": source.arch,
                })
                found.write({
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
        for cache_name in ("templates", "templates.cached_values"):
            try:
                self.env.registry.clear_cache(cache_name)
            except Exception:
                pass

    def _rvs_views_with_placeholder(self, View, names):
        """Views that still show Odoo's stock terms text.

        A failed search is rolled back to a savepoint so a field difference
        cannot abort the module upgrade.
        """
        try:
            with self.env.cr.savepoint():
                return View.search([
                    ("name", "in", names),
                    ("type", "=", "qweb"),
                    ("inherit_id", "=", False),
                    ("arch_db", "ilike", "You should update this document to reflect your"),
                ])
        except Exception:
            return View.browse()
