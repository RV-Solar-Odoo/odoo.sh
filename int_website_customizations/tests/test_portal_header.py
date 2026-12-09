from odoo.fields import Command
from odoo.tests import HttpCase, tagged


@tagged("-at_install", "post_install")
class TestPortalHeader(HttpCase):
    """Customers get a My Portal button and Sign Out on My Portal; staff keep the dropdown."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        company = cls.website.company_id
        cls.customer = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Header Customer",
            "login": "header-customer",
            "password": "header-customer-pass",
            "company_id": company.id,
            "company_ids": [Command.set([company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })
        cls.staff = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Header Staff",
            "login": "header-staff",
            "password": "header-staff-pass",
            "company_id": company.id,
            "company_ids": [Command.set([company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
        })

    def test_customer_gets_my_portal_button_and_sign_out(self):
        self.authenticate("header-customer", "header-customer-pass")
        page = self.url_open("/my-portal")
        self.assertEqual(page.status_code, 200)
        self.assertIn("o_int_my_portal_item", page.text)
        self.assertIn("o_int_my_portal_menu", page.text)
        self.assertIn('href="/my-portal"', page.text)
        self.assertNotIn("js_usermenu", page.text)
        self.assertIn("o_int_sign_out", page.text)
        self.assertIn("Sign Out", page.text)

    def test_staff_keep_the_account_dropdown(self):
        self.authenticate("header-staff", "header-staff-pass")
        page = self.url_open("/my-portal")
        self.assertEqual(page.status_code, 200)
        self.assertIn("js_usermenu", page.text)
        self.assertNotIn("o_int_my_portal_item", page.text)
        self.assertNotIn("o_int_sign_out", page.text)

    def test_signed_out_visitors_get_neither(self):
        page = self.url_open("/")
        self.assertNotIn("o_int_my_portal_item", page.text)
        self.assertNotIn("js_usermenu", page.text)

    def test_my_portal_link_is_active_only_inside_the_portal(self):
        import re
        self.authenticate("header-customer", "header-customer-pass")
        pattern = r'<a href="/my-portal"[^>]*class="[^"]*\bactive\b[^"]*"[^>]*aria-current="page"'
        self.assertRegex(self.url_open("/my-portal").text, pattern)
        self.assertNotRegex(self.url_open("/").text, pattern)
