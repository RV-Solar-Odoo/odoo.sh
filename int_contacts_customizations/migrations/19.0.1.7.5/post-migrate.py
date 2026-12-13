from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    users = env["res.users"].with_context(active_test=False).search([])
    users._int_tag_employee_contact()
    dealers = env["res.partner"].search([("category_id.name", "=", "RVSB Dealer")])
    dealers._int_drop_retail_when_dealer()
