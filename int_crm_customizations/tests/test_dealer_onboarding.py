import base64
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.int_crm_customizations.controllers.main import int_form_record_id
from odoo.addons.int_crm_customizations.models.crm_lead import EXEMPT_FISCAL_POSITION

PDF = base64.b64encode(b"%PDF-1.4\n%%EOF\n")


@tagged("post_install", "-at_install")
class TestDealerOnboarding(TransactionCase):
    """Create Dealer Account converts the lead; the Tax Exemption tab approves everything at once."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Onboarding Dealer",
            "company_id": cls.company.id,
            "currency_id": cls.company.currency_id.id,
        })
        cls.position = cls.env["account.fiscal.position"].search([
            ("name", "=", EXEMPT_FISCAL_POSITION), ("company_id", "in", [cls.company.id, False]),
        ], limit=1) or cls.env["account.fiscal.position"].create({
            "name": EXEMPT_FISCAL_POSITION, "company_id": cls.company.id,
        })
        cls.state = cls.env.ref("base.state_us_5")
        cls.label = cls.env["int.lead.document.label"]._int_by_code("tax_certificate")

    def _lead(self, email, **values):
        return self.env["crm.lead"].create({
            "name": "Onboarding application",
            "contact_name": "Onboarding Dealer",
            "partner_name": "Onboarding Dealer Co",
            "email_from": email,
            "type": "lead",
            "company_id": self.company.id,
            "int_is_dealer_application": True,
            **values,
        })

    def _exempt_lead(self, email):
        lead = self._lead(email, x_is_tax_exempt=True, x_tax_exemption_reason="resale")
        self.env["int.lead.document"].with_context(int_document_no_log=True).create({
            "lead_id": lead.id, "label_id": self.label.id, "upload": PDF, "upload_name": "exempt.pdf",
        })
        return lead

    def _invite(self, lead):
        action = lead.action_int_open_dealer_invite()
        wizard = self.env["int.dealer.invite"].with_context(**action["context"]).create({
            "pricelist_id": self.pricelist.id,
        })
        return wizard.action_confirm()

    def _certificate(self, lead):
        return self.env["int.dealer.certificate"].search([
            ("partner_id", "=", lead.partner_id.commercial_partner_id.id),
            ("cert_type", "=", "sales_tax_exemption"),
        ])

    def test_create_dealer_account_converts_the_lead(self):
        lead = self._lead("onboard-convert@example.com")
        result = self._invite(lead)
        self.assertEqual(lead.type, "opportunity")
        self.assertTrue(lead.int_dealer_account_on)
        first = lead._stage_find(team_id=lead.team_id.id, domain=[("fold", "=", False)])
        self.assertEqual(lead.stage_id, first)
        self.assertIn("Converted to an opportunity", result["params"]["message"])

    def test_an_opportunity_stays_where_it_is(self):
        lead = self._lead("onboard-opp@example.com", type="opportunity")
        stage = self.env["crm.stage"].search([], order="sequence desc", limit=1)
        lead.stage_id = stage
        self._invite(lead)
        self.assertEqual(lead.stage_id, stage)
        self.assertTrue(lead.int_dealer_account_on)

    def test_approve_before_the_account_carries_over_to_my_portal(self):
        lead = self._exempt_lead("onboard-before@example.com")
        expires = fields.Date.today() + timedelta(days=365)
        lead.write({
            "int_tax_cert_state_id": self.state.id,
            "int_tax_cert_number": "EX-123",
            "int_tax_cert_expiration_date": expires,
        })
        self.assertEqual(lead.int_tax_certificate_status, "pending")
        self.assertTrue(lead.int_tax_certificate_pdf)
        lead.action_grant_tax_exemption()
        self.assertTrue(lead.x_tax_exemption_approved)
        self.assertEqual(lead.int_tax_certificate_status, "reviewed")

        self._invite(lead)
        commercial = lead.partner_id.commercial_partner_id.with_company(self.company)
        self.assertTrue(commercial.x_is_tax_exempt)
        self.assertEqual(commercial.property_account_position_id, self.position)
        cert = self._certificate(lead)
        self.assertEqual(len(cert), 1)
        self.assertEqual(cert.status, "valid")
        self.assertEqual((cert.state_id, cert.cert_number, cert.expiration_date), (self.state, "EX-123", expires))

    def test_details_and_approval_after_the_account(self):
        lead = self._exempt_lead("onboard-after@example.com")
        self._invite(lead)
        cert = self._certificate(lead)
        self.assertEqual(cert.status, "needs_details")
        lead.int_tax_cert_number = "EX-456"
        self.assertEqual(cert.cert_number, "EX-456")
        self.assertEqual(cert.status, "needs_details")
        lead.action_grant_tax_exemption()
        self.assertEqual(cert.status, "valid")

    def test_revoke_takes_the_exemption_off_the_contact(self):
        lead = self._exempt_lead("onboard-revoke@example.com")
        self._invite(lead)
        lead.action_grant_tax_exemption()
        commercial = lead.partner_id.commercial_partner_id.with_company(self.company)
        self.assertTrue(commercial.x_is_tax_exempt)
        lead.action_int_revoke_tax_exemption()
        self.assertFalse(lead.x_tax_exemption_approved)
        self.assertFalse(commercial.x_is_tax_exempt)
        self.assertFalse(commercial.property_account_position_id == self.position)

    def test_application_form_marks_the_lead(self):
        Lead = self.env["crm.lead"]
        self.assertTrue(Lead._int_application_values({"int_state_id": str(self.state.id)})["int_is_dealer_application"])
        self.assertNotIn("int_is_dealer_application", Lead._int_application_values({"name": "Contact us"}))

    def test_form_record_id(self):
        self.assertEqual(int_form_record_id('{"id": 7}'), 7)
        self.assertIsNone(int_form_record_id('{"error": "x"}'))
        self.assertIsNone(int_form_record_id("not json"))

    def test_tax_certificate_is_on_the_tax_tab(self):
        arch = self.env.ref("int_crm_customizations.crm_lead_view_form_tax_exemption").arch
        tab = arch[arch.index('name="tax_exemption"'):arch.index('name="int_application"')]
        for name in ("action_grant_tax_exemption", "action_int_revoke_tax_exemption",
                     "int_tax_certificate_pdf", "int_tax_cert_number", "x_tax_exemption_document"):
            self.assertIn(name, tab)


@tagged("post_install", "-at_install")
class TestDealerApplicationThanks(HttpCase):

    def test_thanks_page_offers_an_account(self):
        self.env["ir.config_parameter"].sudo().set_param("auth_signup.invitation_scope", "b2c")
        response = self.url_open("/dealer-application/thank-you")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Thanks for applying", response.text)
        self.assertIn("Create Your Account", response.text)
        self.assertIn("/web/signup?", response.text)
