from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    categories = env["res.partner.category"].search([("name", "=", "RVSB Dealer")])
    if not categories:
        return
    partners = env["res.partner"].with_context(active_test=False).search([
        "|",
        ("category_id", "in", categories.ids),
        ("commercial_partner_id.category_id", "in", categories.ids),
    ])
    orders = env["sale.order"].search([("partner_id", "in", partners.ids)])
    if orders:
        orders.with_context(int_skip_segment=True).write({"int_customer_segment": "wholesale"})
