from odoo import http
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from .test_dealer_documents import DealerDocumentsCommon


@tagged("post_install", "-at_install")
class TestAddressChange(DealerDocumentsCommon, HttpCase):
    """SPEC decision 75: a dealer's business address on file is locked; dealers request a
    change and staff apply or decline it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dealers()
        cls.us = cls.env.ref("base.us")
        cls.dealer.write({
            "street": "1 Old Road", "city": "Provo", "zip": "84601", "state_id": cls.utah.id, "country_id": cls.us.id,
        })
        cls.colorado = cls.env["res.country.state"].search([("code", "=", "CO"), ("country_id", "=", cls.us.id)], limit=1)
        cls.Request = cls.env["int.address.change.request"]
        cls.new_address = {
            "street": "9 New Street", "street2": "Suite 4", "city": "Denver", "zip": "80202",
            "state_id": str(cls.colorado.id), "country_id": str(cls.us.id),
        }

    def _submit(self, user, **overrides):
        return self.Request._int_submit(user, self.company, {**self.new_address, **overrides}, note="We moved.")

    def test_dealer_logins_cannot_change_the_address_on_file(self):
        owner_contact = self.owner.partner_id
        self.assertEqual(owner_contact.street, "1 Old Road")  # synced from the company
        for partner in (owner_contact, self.dealer):
            with self.assertRaises(UserError):
                partner.with_user(self.owner).sudo().write({"street": "2 Sneaky Lane"})
        self.assertEqual(self.dealer.street, "1 Old Road")
        # Unchanged values, and the person's own phone, still save.
        owner_contact.with_user(self.owner).sudo().write({"street": "1 Old Road", "phone": "555-0100"})
        self.assertEqual(owner_contact.phone, "555-0100")

    def test_other_addresses_and_retail_stay_editable(self):
        delivery = self.env["res.partner"].create({
            "name": "Warehouse", "parent_id": self.dealer.id, "type": "delivery", "street": "5 Dock Rd",
        })
        delivery.with_user(self.owner).sudo().write({"street": "6 Dock Rd"})
        self.assertEqual(delivery.street, "6 Dock Rd")
        retail = self.env["res.partner"].create({"name": "Retail Co", "is_company": True})
        retail.with_company(self.company).specific_property_product_pricelist = self.public_pl
        retail_user = self._login(retail, "address-retail@example.com", "owner")
        retail_user.partner_id.with_user(retail_user).sudo().write({"street": "7 Home St"})
        self.assertEqual(retail.street, "7 Home St")
        # A dealer with no address on file yet can fill it in.
        new_dealer = self._dealer("Documents Blank Co")
        blank_owner = self._login(new_dealer, "address-blank@example.com", "owner")
        blank_owner.partner_id.with_user(blank_owner).sudo().write({"street": "8 First St", "city": "Ogden"})
        self.assertEqual(new_dealer.city, "Ogden")
        # Staff can always edit it.
        self.dealer.with_user(self.manager).write({"street": "3 Staff Way"})
        self.assertEqual(self.owner.partner_id.street, "3 Staff Way")

    def test_request_then_apply(self):
        request = self._submit(self.buyer)
        self.assertEqual(request.status, "pending")
        self.assertEqual(self.dealer.street, "1 Old Road")
        self.assertIn("Provo", request.old_address)
        self.assertIn("Denver", request.new_address)
        self.assertEqual(request.activity_id.user_id, self.manager)
        self.assertEqual(self.dealer.int_address_request_pending_id, request)

        mails_before = self.env["mail.mail"].search_count([])
        request.with_user(self.manager).action_int_apply()
        self.assertEqual(request.status, "applied")
        self.assertEqual((self.dealer.street, self.dealer.city, self.dealer.state_id), ("9 New Street", "Denver", self.colorado))
        self.assertEqual(self.owner.partner_id.city, "Denver")  # Odoo passes it on to the contacts
        self.assertFalse(request.activity_id.active)
        self.assertGreater(self.env["mail.mail"].search_count([]), mails_before)
        with self.assertRaises(UserError):
            request.with_user(self.manager).action_int_apply()

    def test_a_new_request_replaces_the_waiting_one_and_decline(self):
        first = self._submit(self.owner)
        second = self._submit(self.owner, street="10 Newer Street")
        self.assertEqual(first.status, "replaced")
        self.assertFalse(first.activity_id.active)
        second.with_user(self.manager).write({"decline_reason": "Please call us first."})
        second.with_user(self.manager).action_int_decline()
        self.assertEqual(second.status, "declined")
        self.assertEqual(self.dealer.street, "1 Old Road")

    def test_who_may_request_and_what(self):
        for user in (self.accountant, self.viewer):
            with self.assertRaises(UserError):
                self._submit(user)
        with self.assertRaises(UserError):
            self._submit(self.owner, street="")
        foreign_state = self.env["res.country.state"].search([("country_id", "!=", self.us.id)], limit=1)
        with self.assertRaises(UserError):
            self._submit(self.owner, state_id=str(foreign_state.id))
        with self.assertRaises(UserError):
            self._submit(self.owner, street="1 Old Road", street2="", city="Provo", zip="84601", state_id=str(self.utah.id))

    def test_portal_pages(self):
        self.authenticate(self.owner.login, self.owner.login)
        account = self.url_open("/my/account")
        self.assertEqual(account.status_code, 200)
        self.assertIn('href="/my/address/change"', account.text)
        page = self.url_open("/my/address/change")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Provo", page.text)
        response = self.url_open("/my/address/change", data={
            **self.new_address, "note": "", "csrf_token": http.Request.csrf_token(self),
        }, allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertTrue(self.Request.search([("partner_id", "=", self.dealer.id), ("status", "=", "pending")]))

        retail = self.env["res.partner"].create({"name": "Retail Page Co", "is_company": True})
        retail.with_company(self.company).specific_property_product_pricelist = self.public_pl
        retail_user = self._login(retail, "address-retail-page@example.com", "owner")
        self.authenticate(retail_user.login, retail_user.login)
        response = self.url_open("/my/address/change", allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
