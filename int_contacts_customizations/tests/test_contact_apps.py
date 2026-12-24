from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.int_contacts_customizations.models.contact_tags import (
    DEALER_TAG,
    RETAIL_TAG,
    VENDOR_TAG,
)


@tagged("post_install", "-at_install")
class TestContactApps(TransactionCase):

    def _action_context(self, xmlid):
        action = self.env.ref(f"int_contacts_customizations.{xmlid}")
        return dict(safe_eval(action.context))

    def _new_from(self, xmlid, **vals):
        Partner = self.env["res.partner"].with_context(**self._action_context(xmlid))
        defaults = Partner.default_get(["category_id", "is_company"])
        return Partner.create({**defaults, "name": "App New Contact", **vals})

    def test_new_in_each_list_gets_its_tag(self):
        retail = self._new_from("action_customers_retail")
        wholesale = self._new_from("action_customers_wholesale")
        vendor = self._new_from("action_vendors_list")
        self.assertEqual(retail.category_id.mapped("name"), [RETAIL_TAG])
        self.assertEqual(wholesale.category_id.mapped("name"), [DEALER_TAG])
        self.assertEqual(vendor.category_id.mapped("name"), [VENDOR_TAG])
        self.assertTrue(retail.is_company)
        self.assertEqual(retail.customer_rank, 1)
        self.assertEqual(vendor.supplier_rank, 1)
        self.assertTrue(wholesale._int_is_wholesale_contact())

    def test_new_contacts_show_on_their_list(self):
        Partner = self.env["res.partner"]
        wholesale = self._new_from("action_customers_wholesale")
        vendor = self._new_from("action_vendors_list")
        for xmlid, partner, shown in (
            ("action_customers_all", wholesale, True),
            ("action_customers_wholesale", wholesale, True),
            ("action_customers_retail", wholesale, False),
            ("action_customers_all", vendor, False),
            ("action_vendors_list", vendor, True),
        ):
            domain = safe_eval(self.env.ref(f"int_contacts_customizations.{xmlid}").domain)
            found = Partner.search([("id", "=", partner.id), *domain])
            self.assertEqual(bool(found), shown, xmlid)

    def test_all_list_asks_retail_or_wholesale(self):
        Partner = self.env["res.partner"].with_context(**self._action_context("action_customers_all"))
        self.assertFalse(Partner.default_get(["category_id"]).get("category_id"))
        partner = Partner.new({"name": "Ask List", "is_company": True})
        partner.int_new_customer_list = "wholesale"
        partner._onchange_int_new_customer_list()
        self.assertEqual(partner.category_id.mapped("name"), [DEALER_TAG])
        partner.int_new_customer_list = "retail"
        partner._onchange_int_new_customer_list()
        self.assertEqual(partner.category_id.mapped("name"), [RETAIL_TAG])

    def test_person_added_inside_a_company_takes_no_list_default(self):
        company = self.env["res.partner"].create({"name": "App Parent", "is_company": True})
        context = {**self._action_context("action_customers_wholesale"), "default_parent_id": company.id}
        defaults = self.env["res.partner"].with_context(**context).default_get(["category_id"])
        self.assertFalse(defaults.get("category_id"))

    def test_tiles_are_on_the_apps_screen_for_internal_users(self):
        internal = self.env.ref("base.group_user")
        for xmlid in ("menu_customers_app", "menu_vendors_app"):
            menu = self.env.ref(f"int_contacts_customizations.{xmlid}")
            self.assertFalse(menu.parent_id)
            self.assertTrue(menu.web_icon_data)
            self.assertIn(internal, menu.group_ids)
