import base64

from odoo.tests import TransactionCase, tagged

from odoo.addons.int_crm_customizations.controllers.main import int_application_extras
from odoo.addons.int_crm_customizations.models.lead_application import APPLICATION_FORM_FIELDS

PDF_B64 = base64.b64encode(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n")


@tagged("post_install", "-at_install")
class TestLeadApplication(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.us = cls.env.ref("base.us")
        States = cls.env["res.country.state"]
        cls.texas = States.search([("country_id", "=", cls.us.id), ("code", "=", "TX")])
        cls.ohio = States.search([("country_id", "=", cls.us.id), ("code", "=", "OH")])
        cls.company = cls.env.company
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Application Dealer",
            "company_id": cls.company.id,
            "currency_id": cls.company.currency_id.id,
        })

    def _lead(self, email, **values):
        return self.env["crm.lead"].create({
            "name": "Dealer application",
            "contact_name": "Sam Applicant",
            "partner_name": "Sunny RV Co",
            "email_from": email,
            "type": "opportunity",
            "company_id": self.company.id,
            "street": "1 Main St",
            "city": "Austin",
            "zip": "78701",
            "state_id": self.texas.id,
            "country_id": self.us.id,
            **values,
        })

    def _billing(self):
        return {
            "int_billing_different": True,
            "int_billing_street": "PO Box 9",
            "int_billing_city": "Columbus",
            "int_billing_state_id": self.ohio.id,
            "int_billing_zip": "43004",
            "int_billing_country_id": self.us.id,
        }

    def test_application_fields_are_offered_to_the_website_editor(self):
        model = self.env["ir.model"]._get("crm.lead")
        writable = model._get_form_writable_fields()
        for name in APPLICATION_FORM_FIELDS:
            self.assertIn(name, writable)
        # Odoo's State stays off the form; the dropdown is int_state_id.
        self.assertNotIn("state_id", writable)
        # The editor fills the dropdowns from a list domain: the 50 states and DC only.
        for name in ("int_state_id", "int_billing_state_id"):
            domain = writable[name]["domain"]
            self.assertIsInstance(domain, list)
            states = self.env["res.country.state"].search(domain)
            self.assertEqual(len(states), 51)
            self.assertIn(self.texas, states)
            self.assertEqual(states.country_id, self.us)

    def test_state_dropdown_becomes_the_lead_state(self):
        Lead = self.env["crm.lead"]
        canada = self.env.ref("base.ca")
        # geoip may have put another country on the form; the US state wins.
        values = Lead._int_application_values({
            "street": "1 Main St", "int_state_id": str(self.texas.id), "country_id": canada.id,
        })
        self.assertEqual(values["state_id"], self.texas.id)
        self.assertEqual(values["country_id"], self.us.id)
        self.assertNotIn("int_state_id", values)
        # A posted id that isn't a US state is ignored.
        ontario = self.env["res.country.state"].search([("country_id", "=", canada.id), ("code", "=", "ON")])
        values = Lead._int_application_values({"city": "Austin", "int_state_id": ontario.id})
        self.assertNotIn("state_id", values)
        values = Lead._int_application_values({"city": "Austin", "int_state_id": "not a number"})
        self.assertNotIn("state_id", values)
        lead = Lead.create({
            "name": "Dealer application",
            **Lead._int_application_values({"street": "1 Main St", "int_state_id": self.texas.id}),
        })
        self.assertEqual((lead.state_id, lead.country_id), (self.texas, self.us))
        self.assertFalse(lead.int_state_id)

    def test_lead_name_gets_the_company_name(self):
        Lead = self.env["crm.lead"]
        values = Lead._int_application_values({
            "name": "Dealer Application", "partner_name": "  Prairie Mobile RV Service ", "int_state_id": self.texas.id,
        })
        self.assertEqual(values["name"], "Dealer Application - Prairie Mobile RV Service")
        # No company given: the plain name. Not added twice. The contact form is left alone.
        self.assertEqual(Lead._int_application_values({"name": "Dealer Application", "int_state_id": ""})["name"], "Dealer Application")
        self.assertEqual(Lead._int_application_values({
            "name": "Dealer Application - Acme", "partner_name": "Acme", "int_state_id": "",
        })["name"], "Dealer Application - Acme")
        self.assertEqual(Lead._int_application_values({"name": "Question", "partner_name": "Acme"})["name"], "Question")

    def test_unticked_billing_box_drops_the_billing_fields(self):
        values = self.env["crm.lead"]._int_application_values({
            "street": "1 Main St",
            "int_billing_street": "PO Box 9",
            "int_billing_state_id": self.ohio.id,
            "int_facebook": "  sunnyrv  ",
            "int_tiktok": "   ",
        })
        self.assertFalse([name for name in values if name.startswith("int_billing")])
        self.assertEqual(values["int_facebook"], "sunnyrv")
        self.assertFalse(values["int_tiktok"])

    def test_ticked_billing_box_keeps_the_billing_state_and_country(self):
        values = self.env["crm.lead"]._int_application_values({
            "street": "1 Main St",
            "int_billing_different": True,
            "int_billing_street": "PO Box 9",
            "int_billing_state_id": str(self.ohio.id),
        })
        self.assertEqual(values["int_billing_state_id"], self.ohio.id)
        self.assertEqual(values["int_billing_country_id"], self.us.id)

    def test_conversion_puts_the_billing_address_under_the_company(self):
        lead = self._lead("convert-app@example.com", int_instagram="@sunnyrv", **self._billing())
        lead._handle_partner_assignment(create_missing=True)
        company = lead.partner_id.commercial_partner_id
        self.assertEqual(company.name, "Sunny RV Co")
        self.assertEqual((company.street, company.state_id), ("1 Main St", self.texas))
        billing = company.child_ids.filtered(lambda child: child.type == "invoice")
        self.assertEqual(len(billing), 1)
        self.assertEqual((billing.street, billing.city, billing.state_id), ("PO Box 9", "Columbus", self.ohio))
        # Social links stay on the lead only.
        self.assertNotIn("int_instagram", company._fields)

    def test_create_dealer_account_makes_the_company_with_its_addresses(self):
        lead = self._lead("invite-app@example.com", **self._billing())
        action = lead.action_int_open_dealer_invite()
        self.env["int.dealer.invite"].with_context(**action["context"]).create({
            "pricelist_id": self.pricelist.id,
        }).action_confirm()
        person = lead.partner_id
        company = person.commercial_partner_id
        self.assertNotEqual(person, company)
        self.assertEqual(person.name, "Sam Applicant")
        self.assertEqual(company.street, "1 Main St")
        self.assertEqual(company.company_id, self.company)
        billing = company.child_ids.filtered(lambda child: child.type == "invoice")
        self.assertEqual(billing.street, "PO Box 9")
        # Running it again doesn't add a second billing address.
        action = lead.action_int_open_dealer_invite()
        self.env["int.dealer.invite"].with_context(**action["context"]).create({
            "pricelist_id": self.pricelist.id,
        }).action_confirm()
        self.assertEqual(len(company.child_ids.filtered(lambda child: child.type == "invoice")), 1)

    def test_an_existing_address_is_not_overwritten_and_the_lead_keeps_what_was_typed(self):
        existing = self.env["res.partner"].create({
            "name": "Existing Dealer",
            "email": "existing-app@example.com",
            "street": "50 Old Rd",
            "city": "Dallas",
        })
        lead = self._lead("existing-app@example.com")
        lead.action_int_send_dealer_account_email()
        self.assertEqual(lead.partner_id, existing)
        self.assertEqual(existing.street, "50 Old Rd")
        self.assertEqual(lead.street, "1 Main St")

    def test_an_empty_contact_gets_the_application_address(self):
        existing = self.env["res.partner"].create({
            "name": "Checkout Only",
            "email": "empty-app@example.com",
        })
        lead = self._lead("empty-app@example.com")
        lead.action_int_send_dealer_account_email()
        self.assertEqual(lead.partner_id, existing)
        self.assertEqual((existing.street, existing.city, existing.state_id), ("1 Main St", "Austin", self.texas))


SAVED_LAYOUT = """<t t-name="int_test.saved_application"><section class="s_website_form"><form data-model_name="crm.lead">
<div class="s_website_form_rows row s_col_no_bgcolor">
<div data-name="Field" class="s_website_form_field mb-3 col-12 o_int_addr o_int_addr_first" data-type="char"><div class="row"><label class="col-sm-auto s_website_form_label" style="width: 200px"><span class="s_website_form_label_content">Business Address</span></label><div class="col-sm int-places-field"><input class="form-control s_website_form_input" name="street" placeholder="Street address" autocomplete="off" aria-label="Business Address, street"/></div></div></div>
<div data-name="Field" class="s_website_form_field mb-3 col-12 o_int_addr o_int_addr_line" data-type="char"><div class="row"><label class="col-sm-auto s_website_form_label o_int_addr_label_spacer" style="width: 200px"><span class="s_website_form_label_content">Street2</span></label><div class="col-sm"><input class="form-control s_website_form_input" name="street2" placeholder="Apt, suite, unit (optional)" aria-label="Street2"/></div></div></div>
<div class="col-12 mb-3 o_int_addr_row"><div class="row"><div class="col-sm-auto d-none d-sm-block" aria-hidden="true" style="width: 200px;"/><div class="col-sm"><div class="row g-2">
<div data-name="Field" class="s_website_form_field o_int_addr o_int_addr_cell col-12 col-sm-6" data-type="char"><div class="row"><label class="col-sm-auto s_website_form_label o_int_addr_label_hidden"><span class="s_website_form_label_content">City</span></label><div class="col-sm"><input class="form-control s_website_form_input" name="city" placeholder="City" aria-label="City"/></div></div></div>
<div data-name="Field" class="s_website_form_field o_int_addr o_int_addr_cell col-7 col-sm-3" data-type="many2one"><div class="row"><label class="col-sm-auto s_website_form_label o_int_addr_label_hidden"><span class="s_website_form_label_content">State</span></label><div class="col-sm"><select class="form-select s_website_form_input" name="int_state_id" aria-label="State"><option value="">State</option><option value="52">Texas</option></select></div></div></div>
<div data-name="Field" class="s_website_form_field o_int_addr o_int_addr_cell col-5 col-sm-3" data-type="char"><div class="row"><label class="col-sm-auto s_website_form_label o_int_addr_label_hidden"><span class="s_website_form_label_content">Zip</span></label><div class="col-sm"><input class="form-control s_website_form_input" name="zip" placeholder="ZIP" aria-label="Zip"/></div></div></div>
</div></div></div></div>
<div data-name="Field" class="s_website_form_field mb-3 col-12" data-type="char"><div class="row"><label class="col-sm-auto s_website_form_label"><span class="s_website_form_label_content">Industry</span></label><div class="col-sm"><input class="form-control s_website_form_input" name="x_industry" aria-label="Kept"/></div></div></div>
</div></form></section></t>"""


@tagged("post_install", "-at_install")
class TestApplicationFormCleanup(TransactionCase):

    def test_saved_layout_is_taken_out_of_the_page(self):
        from odoo.addons.int_crm_customizations.models.application_form_cleanup import clean_views

        page = self.env["ir.ui.view"].create({
            "name": "Saved application", "type": "qweb", "key": "int_test.saved_application", "arch": SAVED_LAYOUT,
        })
        portal = self.env["ir.ui.view"].create({
            "name": "Addresses", "type": "qweb", "key": "int_test.addresses",
            "arch": '<t t-name="int_test.addresses"><div class="o_int_addr_head">Addresses</div></t>',
        })
        portal_arch = portal.arch_db
        clean_views(self.env)
        arch = page.arch_db
        for left in ("o_int_addr", "int-places-", "Street address", "Apt, suite", 'placeholder="City"',
                     'placeholder="ZIP"', 'value=""', "Business Address", 'autocomplete="off"', "col-sm-3"):
            self.assertNotIn(left, arch)
        # Back to one field per row, in the order they were shown, with their own labels.
        names = [name for name in ("street", "street2", "city", "int_state_id", "zip", "x_industry")]
        positions = [arch.index('name="%s"' % name) for name in names]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(arch.count('class="s_website_form_field mb-3 col-12"'), 6)
        self.assertIn(">Street<", arch)
        self.assertIn('aria-label="Kept"', arch)
        self.assertIn('<option value="52">Texas</option>', arch)
        # Other templates with their own o_int_addr_* classes are left alone; a second run changes nothing.
        self.assertEqual(portal.arch_db, portal_arch)
        self.assertFalse(clean_views(self.env))


@tagged("post_install", "-at_install")
class TestApplicationNotice(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.us = cls.env.ref("base.us")
        cls.texas = cls.env["res.country.state"].search([("country_id", "=", cls.us.id), ("code", "=", "TX")])

    def test_the_notice_lists_what_was_submitted_and_skips_blanks(self):
        lead = self.env["crm.lead"].create({
            "name": "Dealer Application",
            "contact_name": "Sam Applicant",
            "partner_name": "Sunny RV Co",
            "email_from": "apply@example.com",
            "phone": "555-0100",
            "website": "https://sunny.example",
            "street": "1 Main St",
            "city": "Austin",
            "zip": "78701",
            "state_id": self.texas.id,
            "country_id": self.us.id,
            "description": "<p>We install systems.</p>",
            "x_is_tax_exempt": True,
            "x_tax_exemption_reason": "resale",
            "int_instagram": "@sunnyrv",
        })
        label = self.env["int.lead.document.label"]._int_by_code("business_license")
        self.env["int.lead.document"].create({
            "lead_id": lead.id,
            "label_id": label.id,
            "upload": PDF_B64,
            "upload_name": "license.pdf",
        })
        body = str(lead._int_application_notice([("If Other, please describe", "Mobile install van")]))
        for part in (
            "Sunny RV Co", "Sam Applicant", "apply@example.com", "555-0100", "https://sunny.example",
            "1 Main St", "Austin", "Texas", "78701", "@sunnyrv", "Copy of Business License", "license.pdf",
            "We install systems.", "Mobile install van", "Yes", "Resale",
        ):
            self.assertIn(part, body)
        self.assertNotIn("Billing address", body)
        self.assertNotIn("Facebook", body)
        self.assertNotIn("<p>We install", body)
        # A company name with a percent sign stays literal.
        lead.partner_name = "100% Solar"
        self.assertIn("100% Solar", str(lead._int_application_notice()))

        lead._int_notify_application()
        note = lead.message_ids.filtered(lambda message: "Dealer application" in (message.subject or ""))
        self.assertEqual(len(note), 1)
        self.assertEqual(note.subject, "Dealer application: 100% Solar")
        self.assertIn("Sam Applicant", note.body)

    def test_custom_answers_are_kept_and_ids_and_files_are_not(self):
        extras = int_application_extras(self.env, {
            "If Other, please describe": "Boat repair",
            "email_from": "already@example.com",
            "int_state_id": "9",
            "x_studio_tax_exempt": "Yes",
            "csrf_token": "secret",
            "empty": "  ",
        })
        self.assertEqual(extras, [("If Other, please describe", "Boat repair")])
