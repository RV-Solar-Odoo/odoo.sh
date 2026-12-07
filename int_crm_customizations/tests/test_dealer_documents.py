import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields, http
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, tagged

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class DealerDocumentsCommon:

    @classmethod
    def _setup_dealers(cls):
        env = cls.env
        cls.website = env.ref("website.default_website")
        cls.company = cls.website.company_id
        public = env.ref("base.public_user").partner_id.commercial_partner_id
        cls.public_pl = public.with_company(cls.company).property_product_pricelist
        if not cls.public_pl:
            cls.public_pl = env["product.pricelist"].create({"name": "Documents Public"})
            public.with_company(cls.company).specific_property_product_pricelist = cls.public_pl
        cls.dealer_pl = env["product.pricelist"].create({"name": "Documents Dealer"})
        cls.manager = env["res.users"].with_context(no_reset_password=True).create({
            "name": "Documents Manager",
            "login": "documents-manager@example.com",
            "email": "documents-manager@example.com",
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([env.ref("sales_team.group_sale_manager").id])],
        })
        cls.utah = env["res.country.state"].search([("code", "=", "UT"), ("country_id", "=", env.ref("base.us").id)], limit=1)
        cls.dealer = cls._dealer("Documents Dealer Co")
        cls.dealer.user_id = cls.manager
        cls.owner = cls._login(cls.dealer, "documents-owner@example.com", "owner")
        cls.accountant = cls._login(cls.dealer, "documents-accountant@example.com", "accountant")
        cls.buyer = cls._login(cls.dealer, "documents-buyer@example.com", "buyer")
        cls.viewer = cls._login(cls.dealer, "documents-viewer@example.com", "viewer")
        cls.other_dealer = cls._dealer("Documents Other Co")
        cls.other_owner = cls._login(cls.other_dealer, "documents-other@example.com", "owner")

        Label = env["int.lead.document.label"]
        cls.license_label = Label._int_by_code("business_license")
        cls.agreement_label = Label._int_by_code("dealer_agreement")
        cls.lead = env["crm.lead"].create({
            "name": "Documents Application",
            "partner_id": cls.dealer.id,
            "company_id": cls.company.id,
            "user_id": cls.manager.id,
        })
        cls.license_doc = cls._lead_document(cls.lead, cls.license_label, "license.pdf")
        other_lead = env["crm.lead"].create({
            "name": "Other Application", "partner_id": cls.other_dealer.id, "company_id": cls.company.id,
        })
        cls.other_doc = cls._lead_document(other_lead, cls.license_label, "other-license.pdf")

    @classmethod
    def _dealer(cls, name):
        partner = cls.env["res.partner"].create({
            "name": name, "is_company": True, "email": f"{name.split()[1].lower()}@example.com",
            "country_id": cls.env.ref("base.us").id,
        })
        partner.with_company(cls.company).specific_property_product_pricelist = cls.dealer_pl
        return partner

    @classmethod
    def _login(cls, company_partner, login, role):
        contact = cls.env["res.partner"].create({
            "name": login.split("@")[0], "parent_id": company_partner.id, "email": login, "int_portal_role": role,
        })
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": contact.name,
            "login": login,
            "password": login,
            "partner_id": contact.id,
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })

    @classmethod
    def _lead_document(cls, lead, label, name):
        return cls.env["int.lead.document"].with_context(int_document_no_log=True).create({
            "lead_id": lead.id,
            "label_id": label.id,
            "upload": base64.b64encode(PDF),
            "upload_name": name,
        })

    def _submit(self, user, replaces=None, **values):
        values = {"cert_type": "resale", "state_id": str(self.utah.id), **values}
        return self.env["int.dealer.certificate"]._int_portal_submit(
            user, self.company, values, "cert.pdf", PDF, replaces=replaces,
        )


@tagged("post_install", "-at_install")
class TestDealerDocuments(DealerDocumentsCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dealers()

    def test_application_documents_come_live_from_the_lead(self):
        documents = self.dealer._int_application_documents(self.company)
        self.assertEqual(documents, self.license_doc)
        self.assertNotIn(self.other_doc, documents)
        self.assertFalse(self.dealer._int_dealer_agreement(self.company))

        agreement = self._lead_document(self.lead, self.agreement_label, "agreement.pdf")
        self.assertEqual(self.dealer._int_dealer_agreement(self.company), agreement)
        self.assertNotIn(agreement, self.dealer._int_application_documents(self.company))

    def test_replacing_an_application_file_keeps_the_label_and_needs_review(self):
        with self.assertRaises(AccessError):
            self.license_doc._int_portal_replace(self.buyer, "new.pdf", PDF)
        new = self.license_doc._int_portal_replace(self.accountant, "new.pdf", PDF)
        self.assertEqual(new.label_id, self.license_label)
        self.assertEqual(new.lead_id, self.lead)
        self.assertEqual(new.int_replaces_id, self.license_doc)
        self.assertFalse(new.reviewed)
        self.assertEqual(self.dealer._int_application_documents(self.company), new)
        self.assertIn(self.license_doc, self.lead.int_document_ids)
        self.assertTrue(self.lead.activity_ids.filtered(lambda act: act.user_id == self.manager))

    def test_replaced_certificate_stays_valid_until_the_new_one_is_approved(self):
        with self.assertRaises(AccessError):
            self._submit(self.buyer)
        first = self._submit(self.owner, cert_number="R-1")
        self.assertEqual(first.status, "pending_review")
        self.assertEqual(first.int_review_activity_id.user_id, self.manager)
        self.assertEqual(first.int_review_activity_id.res_id, self.lead.id)
        with self.assertRaises(AccessError):
            first.with_user(self.owner).action_approve()
        first.with_user(self.manager).action_approve()
        self.assertEqual(first.status, "valid")
        self.assertFalse(first.int_review_activity_id.active)
        self.assertEqual(first.reviewed_by_id, self.manager)
        with self.assertRaises(UserError):
            self._submit(self.owner)

        second = self._submit(self.accountant, replaces=first, cert_number="R-2")
        self.assertEqual((second.status, first.status), ("pending_review", "valid"))
        self.assertEqual((second.cert_type, second.state_id), (first.cert_type, first.state_id))
        with self.assertRaises(UserError):
            self._submit(self.owner, replaces=first)
        second.with_user(self.manager).action_approve()
        self.assertEqual((first.status, second.status), ("superseded", "valid"))
        listed = self.env["int.dealer.certificate"]._int_dealer_certificates(self.dealer, self.company)
        self.assertEqual(listed, second)

    def test_reject_needs_a_note_and_emails_the_dealer(self):
        cert = self._submit(self.owner)
        with self.assertRaises(UserError):
            cert.with_user(self.manager).action_reject()
        cert.review_note = "The file is unreadable."
        cert.with_user(self.manager).action_reject()
        self.assertEqual(cert.status, "rejected")
        mail = self.env["mail.mail"].search([("model", "=", cert._name), ("res_id", "=", cert.id)])
        self.assertIn(self.owner.partner_id, mail.recipient_ids)
        self.assertIn(self.accountant.partner_id, mail.recipient_ids)
        self.assertNotIn(self.buyer.partner_id, mail.recipient_ids)

    def test_reminders_go_out_once_per_threshold_then_it_expires(self):
        today = fields.Date.context_today(self.env["int.dealer.certificate"])
        self.company.int_cert_reminder_days = "60,30,7"
        cert = self._submit(self.owner, expiration_date=str(today + timedelta(days=45)))
        cert.with_user(self.manager).action_approve()
        self.assertEqual(cert.status, "expiring")

        def mails():
            return self.env["mail.mail"].search_count([
                ("model", "=", cert._name),
                ("res_id", "=", cert.id),
                ("recipient_ids", "in", self.owner.partner_id.ids),
            ])

        Cert = self.env["int.dealer.certificate"]
        Cert._int_cron_certificates()
        self.assertEqual((mails(), cert.reminder_sent_days), (1, "60"))
        Cert._int_cron_certificates()
        self.assertEqual(mails(), 1)
        cert.expiration_date = today + timedelta(days=5)
        Cert._int_cron_certificates()
        self.assertEqual((mails(), cert.reminder_sent_days), (2, "60,30,7"))
        cert.expiration_date = today - timedelta(days=1)
        Cert._int_cron_certificates()
        self.assertEqual((mails(), cert.status), (3, "expired"))

    def test_uploads_are_checked(self):
        with self.assertRaises(UserError):
            self.env["int.dealer.certificate"]._int_portal_submit(
                self.owner, self.company, {"cert_type": "resale"}, "cert.pdf", b"not a pdf at all",
            )
        with self.assertRaises(UserError):
            self.env["int.dealer.certificate"]._int_portal_submit(
                self.owner, self.company, {"cert_type": "resale"}, "cert.exe", PDF,
            )
        # Other isn't a panel; those files go under Other Documents.
        with self.assertRaises(UserError):
            self.env["int.dealer.certificate"]._int_portal_submit(
                self.owner, self.company, {"cert_type": "other"}, "cert.pdf", PDF,
            )
        with self.assertRaises(AccessError):
            self.dealer._int_portal_set_logo(self.accountant, "logo.png", PNG)
        with self.assertRaises(UserError):
            self.dealer._int_portal_set_logo(self.owner, "logo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>")
        self.dealer._int_portal_set_logo(self.owner, "logo.png", PNG)
        self.assertTrue(self.dealer.image_1920)

    def test_approved_tax_certificate_refreshes_the_contact_file(self):
        self.dealer.with_company(self.company).x_is_tax_exempt = True
        cert = self._submit(self.owner, cert_type="sales_tax_exemption")
        cert.with_user(self.manager).action_approve()
        self.assertEqual(self.dealer.with_company(self.company).x_tax_exemption_document_filename, "cert.pdf")

    def test_application_files_become_certificates_the_dealer_completes(self):
        self.dealer.state_id = self.utah
        exempt_label = self.env["int.lead.document.label"]._int_by_code("tax_certificate")
        exempt_doc = self._lead_document(self.lead, exempt_label, "exempt.pdf")
        Lead = self.registry["crm.lead"]
        numbers = {"business_license": "BL-77"}
        with patch.object(Lead, "_int_application_number", lambda lead, cert_type: numbers.get(cert_type, "")):
            certs = self.lead._int_documents_to_certificates(self.dealer, self.company)
        license_cert = certs.filtered(lambda cert: cert.cert_type == "business_license")
        exempt_cert = certs.filtered(lambda cert: cert.cert_type == "sales_tax_exemption")
        self.assertEqual((license_cert.lead_document_id, exempt_cert.lead_document_id), (self.license_doc, exempt_doc))
        self.assertEqual((license_cert.cert_number, exempt_cert.cert_number), ("BL-77", False))
        self.assertEqual(certs.state_id, self.utah)
        self.assertEqual(set(certs.mapped("status")), {"needs_details"})
        # Shown in Certificates, so no longer under Application Documents.
        self.assertFalse(self.dealer._int_application_documents(self.company))
        self.assertFalse(self.lead._int_documents_to_certificates(self.dealer, self.company))

        values = {"state_id": str(self.utah.id), "cert_number": "EX-1", "issue_date": "2026-11-20"}
        with self.assertRaises(AccessError):
            exempt_cert._int_portal_details(self.buyer, values)
        with self.assertRaises(AccessError):
            exempt_cert._int_portal_details(self.other_owner, values)
        exempt_cert._int_portal_details(self.accountant, values)
        self.assertEqual((exempt_cert.status, exempt_cert.cert_number), ("pending_review", "EX-1"))
        self.assertEqual(str(exempt_cert.issue_date), "2026-11-20")
        self.assertEqual(exempt_cert.int_review_activity_id.user_id, self.manager)
        with self.assertRaises(UserError):
            exempt_cert._int_portal_details(self.owner, values)
        # Staff can still approve one the dealer hasn't completed.
        license_cert.with_user(self.manager).action_approve()
        self.assertEqual(license_cert.status, "valid")

    def test_dealer_uploads_other_documents_and_answers_requests(self):
        Document = self.env["int.dealer.document"]
        with self.assertRaises(AccessError):
            Document._int_portal_upload(self.buyer, self.company, "W-9", "w9.pdf", PDF)
        with self.assertRaises(UserError):
            Document._int_portal_upload(self.owner, self.company, "  ", "w9.pdf", PDF)
        with self.assertRaises(UserError):
            Document._int_portal_upload(self.owner, self.company, "W-9", "w9.exe", PDF)
        w9 = Document._int_portal_upload(self.owner, self.company, "W-9", "w9.pdf", PDF)
        self.assertEqual((w9.status, w9.partner_id, w9.file_name), ("received", self.dealer, "w9.pdf"))
        self.assertEqual(w9.int_review_activity_id.user_id, self.manager)
        w9.with_user(self.manager).action_mark_reviewed()
        self.assertEqual(w9.status, "reviewed")
        self.assertFalse(w9.int_review_activity_id.active)

        request = Document.with_user(self.manager).create({
            "name": "Certificate of Insurance", "partner_id": self.owner.partner_id.id, "request_note": "For net terms",
        })
        self.assertEqual((request.status, request.partner_id, request.requested_by_id), ("requested", self.dealer, self.manager))
        mail = self.env["mail.mail"].search([("model", "=", request._name), ("res_id", "=", request.id)])
        self.assertIn(self.owner.partner_id, mail.recipient_ids)
        self.assertIn("/my/documents", mail.body_html)
        with self.assertRaises(AccessError):
            Document._int_portal_upload(self.other_owner, self.company, "", "coi.pdf", PDF, request_id=request.id)
        Document._int_portal_upload(self.accountant, self.company, "", "coi.pdf", PDF, request_id=request.id)
        self.assertEqual((request.status, request.file_name, request.submitted_by_id), ("received", "coi.pdf", self.accountant))
        with self.assertRaises(UserError):
            Document._int_portal_upload(self.owner, self.company, "", "coi.pdf", PDF, request_id=request.id)
        self.assertEqual(Document._int_dealer_documents(self.dealer, self.company), request | w9)
        self.assertEqual(self.dealer.int_dealer_document_count, 2)

        staff = Document.with_user(self.manager).create({
            "name": "Signed credit app", "partner_id": self.dealer.id, "upload": base64.b64encode(PDF), "upload_name": "credit.pdf",
        })
        self.assertEqual((staff.status, staff.file_name), ("reviewed", "credit.pdf"))

    def _request_from(self, lead, name="Certificate of Insurance"):
        return self.env["int.dealer.document"].with_user(self.manager).create({
            "name": name, "lead_id": lead.id, "request_note": "For net terms",
        })

    def test_request_from_a_dealer_lead_goes_to_my_portal(self):
        request = self._request_from(self.lead)
        self.assertEqual((request.channel, request.partner_id, request.status), ("portal", self.dealer, "requested"))
        self.assertFalse(request.sudo().access_token)
        self.assertIn(request, self.env["int.dealer.document"]._int_dealer_documents(self.dealer, self.company))
        self.assertIn("Certificate of Insurance", self.lead.message_ids[0].body)
        self.env["int.dealer.document"]._int_portal_upload(self.owner, self.company, "", "coi.pdf", PDF, request_id=request.id)
        self.assertEqual(request.status, "received")
        self.assertEqual(request.int_review_activity_id.user_id, self.manager)

    def test_request_from_an_applicant_lead_sends_an_upload_link(self):
        retail = self.env["res.partner"].create({"name": "Applicant Co", "is_company": True, "email": "applicant@example.com"})
        retail.with_company(self.company).specific_property_product_pricelist = self.public_pl
        self._login(retail, "applicant-login@example.com", "owner")
        lead = self.env["crm.lead"].create({
            "name": "Applicant", "partner_id": retail.id, "email_from": "applicant@example.com",
            "company_id": self.company.id, "user_id": self.manager.id,
        })
        request = self._request_from(lead)
        token = request.sudo().access_token
        self.assertEqual((request.channel, request.partner_id, request.status), ("link", self.env["res.partner"], "requested"))
        self.assertTrue(token)
        self.assertEqual(request._int_link_state(), "open")
        mail = self.env["mail.mail"].search([("model", "=", request._name), ("res_id", "=", request.id)])
        self.assertIn("applicant@example.com", mail.email_to)
        self.assertIn(f"/dealer-documents/upload/{request.id}/{token}", mail.body_html)
        self.assertNotIn(request, self.env["int.dealer.document"]._int_dealer_documents(retail, self.company))

        Document = self.env["int.dealer.document"]
        self.assertFalse(Document._int_link_request(request.id, "wrong"))
        self.assertFalse(Document._int_link_request(request.id, ""))
        link = Document._int_link_request(request.id, token)
        with self.assertRaises(UserError):
            link._int_link_upload("coi.exe", PDF)
        link._int_link_upload("coi.pdf", PDF)
        self.assertEqual((request.status, request.file_name), ("received", "coi.pdf"))
        self.assertEqual(request.lead_document_id.lead_id, lead)
        self.assertEqual(request.lead_document_id.label_id.name, "Certificate of Insurance")
        self.assertFalse(request.sudo().access_token)
        self.assertEqual(request.int_review_activity_id.user_id, self.manager)
        self.assertEqual(request.int_review_activity_id.res_id, lead.id)
        with self.assertRaises(UserError):
            link._int_link_upload("coi.pdf", PDF)
        request.with_user(self.manager).action_mark_reviewed()
        self.assertTrue(request.lead_document_id.reviewed)

    def test_upload_links_expire_and_can_be_sent_again_or_cancelled(self):
        lead = self.env["crm.lead"].create({"name": "Walk-in", "email_from": "walkin@example.com", "company_id": self.company.id})
        request = self._request_from(lead, "W-9")
        first = request.sudo().access_token
        request.sudo().link_expires_on = fields.Datetime.now() - timedelta(days=1)
        self.assertEqual(request._int_link_state(), "expired")
        with self.assertRaises(UserError):
            request._int_link_upload("w9.pdf", PDF)
        request.with_user(self.manager).action_resend_request()
        self.assertEqual(request._int_link_state(), "open")
        self.assertNotEqual(request.sudo().access_token, first)
        self.assertFalse(self.env["int.dealer.document"]._int_link_request(request.id, first))
        request.with_user(self.manager).action_cancel_request()
        self.assertEqual((request.status, request._int_link_state()), ("cancelled", "cancelled"))

        no_email = self.env["crm.lead"].create({"name": "No email", "company_id": self.company.id})
        with self.assertRaises(UserError):
            no_email.with_user(self.manager).action_int_request_document()
        with self.assertRaises(UserError):
            self._request_from(no_email)


@tagged("post_install", "-at_install")
class TestDealerDocumentsOnLeadAndContact(DealerDocumentsCommon, TransactionCase):
    """Dealer uploads show on the lead/opportunity and the contact, and always reach a reviewer."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dealers()
        cls.salesman = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Documents Salesman",
            "login": "documents-salesman@example.com",
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("sales_team.group_sale_salesman").id])],
        })
        cls.reviewer = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Documents Reviewer",
            "login": "documents-reviewer@example.com",
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("sales_team.group_sale_manager").id])],
        })
        cls.leader = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Documents Team Leader",
            "login": "documents-leader@example.com",
            "company_id": cls.company.id,
            "company_ids": [Command.set([cls.company.id])],
            "group_ids": [Command.set([cls.env.ref("sales_team.group_sale_manager").id])],
        })
        cls.team = cls.env["crm.team"].create({
            "name": "Documents Team", "user_id": cls.leader.id, "company_id": cls.company.id,
        })
        cls.company.int_cert_reviewer_id = False

    def test_existing_documents_show_on_the_lead_and_every_contact_of_the_dealer(self):
        cert = self._submit(self.owner, cert_number="R-1")
        w9 = self.env["int.dealer.document"]._int_portal_upload(self.owner, self.company, "W-9", "w9.pdf", PDF)
        other_cert = self._submit(self.other_owner, cert_number="X-1")

        lead = self.lead.with_user(self.manager)
        self.assertEqual(lead.int_dealer_certificate_ids, cert)
        self.assertEqual(lead.int_dealer_other_document_ids, w9)
        self.assertEqual(lead.int_cert_status, "pending_review")
        # A second opportunity of the same dealer, linked to a person, shows them too.
        person_lead = self.env["crm.lead"].create({
            "name": "Second Opportunity", "partner_id": self.buyer.partner_id.id, "company_id": self.company.id,
        })
        self.assertEqual(person_lead.int_dealer_certificate_ids, cert)

        for partner in (self.dealer, self.buyer.partner_id):
            partner = partner.with_user(self.manager)
            self.assertEqual(partner.int_dealer_certificate_ids, cert)
            self.assertEqual(partner.int_dealer_other_document_ids, w9)
            self.assertNotIn(other_cert, partner.int_dealer_certificate_ids)

        cert.with_user(self.manager).action_approve()
        self.dealer.invalidate_recordset(["int_cert_status"])
        self.assertEqual(self.dealer.with_user(self.manager).int_cert_status, "valid")

        # Another company's lead for the same dealer shows nothing.
        other_company = self.env["res.company"].create({"name": "Documents Other Company"})
        elsewhere = self.env["crm.lead"].create({
            "name": "Elsewhere", "partner_id": self.dealer.id, "company_id": other_company.id,
        })
        self.assertFalse(elsewhere.int_dealer_certificate_ids)
        self.assertFalse(elsewhere.int_dealer_other_document_ids)

    def test_upload_notes_the_lead_and_contact_and_the_todo_closes_on_review(self):
        cert = self._submit(self.owner, cert_number="R-1")
        todo = cert.int_review_activity_id
        self.assertEqual((todo.res_model, todo.res_id, todo.user_id), ("crm.lead", self.lead.id, self.manager))
        self.assertIn(cert.display_name, self.lead.message_ids[0].body)
        self.assertIn(cert.display_name, self.dealer.message_ids[0].body)

        action = cert.with_user(self.manager).action_int_open_review()
        self.assertEqual((action["res_id"], action["target"]), (cert.id, "new"))
        result = cert.with_user(self.manager).with_context(int_review_dialog=True).action_approve()
        self.assertEqual(result, {"type": "ir.actions.act_window_close"})
        self.assertFalse(todo.active)

        rejected = self._submit(self.owner, cert_type="business_license", cert_number="B-1")
        rejected.review_note = "Unreadable."
        self.assertIs(rejected.with_user(self.manager).action_reject(), True)
        self.assertFalse(rejected.int_review_activity_id.active)

    def test_the_todo_always_reaches_someone(self):
        def reviewer():
            return self.dealer._int_document_reviewer(self.company, self.lead)

        self.lead.write({"user_id": self.salesman.id, "team_id": self.team.id})
        self.assertEqual(reviewer(), self.salesman)
        self.lead.write({"user_id": False, "team_id": self.team.id})
        self.assertEqual(reviewer(), self.manager)  # the contact's salesperson
        self.dealer.user_id = False
        self.company.int_cert_reviewer_id = self.reviewer
        self.assertEqual(reviewer(), self.reviewer)
        self.company.int_cert_reviewer_id = False
        self.assertEqual(reviewer(), self.leader)
        # A portal user as salesperson is skipped.
        self.lead.write({"user_id": self.owner.id, "team_id": self.team.id})
        self.assertEqual(reviewer(), self.leader)
        self.lead.write({"user_id": False, "team_id": self.team.id})

        w9 = self.env["int.dealer.document"]._int_portal_upload(self.owner, self.company, "W-9", "w9.pdf", PDF)
        self.assertEqual(w9.int_review_activity_id.user_id, self.leader)
        self.assertEqual(w9.int_review_activity_id.res_id, self.lead.id)

    def test_a_dealer_without_a_lead_gets_the_todo_on_the_contact(self):
        self.lead.partner_id = False
        cert = self._submit(self.owner, cert_number="R-1")
        todo = cert.int_review_activity_id
        self.assertEqual((todo.res_model, todo.res_id, todo.user_id), ("res.partner", self.dealer.id, self.manager))

    def test_a_replaced_application_file_alerts_without_a_lead_salesperson(self):
        self.lead.write({"user_id": False, "team_id": self.team.id})
        self.dealer.user_id = False
        new = self.license_doc._int_portal_replace(self.owner, "new.pdf", PDF)
        todo = new.int_review_activity_id
        self.assertEqual((todo.res_id, todo.user_id), (self.lead.id, self.leader))
        new.reviewed = True
        self.assertFalse(todo.active)

@tagged("post_install", "-at_install")
class TestDealerDocumentsPortal(DealerDocumentsCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dealers()

    def test_every_role_sees_the_page_and_only_its_own_files(self):
        self.authenticate(self.viewer.login, self.viewer.login)
        page = self.url_open("/my/documents")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Application Documents", page.text)
        self.assertIn("Not signed yet", page.text)
        self.assertNotIn('action="/my/documents/certificates"', page.text)
        self.assertNotIn('href="/my/customer-quotes/settings"', page.text)
        own = self.url_open(f"/my/documents/file/application/{self.license_doc.id}")
        self.assertEqual(own.status_code, 200)
        other = self.url_open(f"/my/documents/file/application/{self.other_doc.id}")
        self.assertEqual(other.status_code, 404)

    def test_owner_gets_the_forms(self):
        self.authenticate(self.owner.login, self.owner.login)
        page = self.url_open("/my/documents")
        self.assertIn('action="/my/documents/certificates"', page.text)
        # The logo is read-only here; the owner changes it in Quote Settings.
        self.assertIn('href="/my/customer-quotes/settings"', page.text)
        home = self.url_open("/my")
        self.assertIn('href="/my/documents"', home.text)

    def test_retail_customers_have_no_documents_page(self):
        retail = self.env["res.partner"].create({"name": "Documents Retail", "email": "documents-retail@example.com"})
        retail.with_company(self.company).specific_property_product_pricelist = self.public_pl
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Documents Retail",
            "login": "documents-retail@example.com",
            "password": "documents-retail@example.com",
            "partner_id": retail.id,
            "company_id": self.company.id,
            "company_ids": [Command.set([self.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])],
        })
        self.authenticate(user.login, user.login)
        page = self.url_open("/my/documents", allow_redirects=False)
        self.assertIn(page.status_code, (302, 303))
        self.assertEqual(self.url_open(f"/my/documents/file/application/{self.license_doc.id}").status_code, 404)

    def test_panels_previews_and_other_documents(self):
        image = self.env["int.dealer.document"]._int_portal_upload(self.owner, self.company, "Logo sheet", "sheet.png", PNG)
        other = self.env["int.dealer.document"]._int_portal_upload(self.other_owner, self.company, "W-9", "w9.pdf", PDF)
        self.authenticate(self.owner.login, self.owner.login)
        page = self.url_open("/my/documents")
        for text in ("Business License", "Resale Certificate", "Sales Tax Exemption", "Other Documents", "Logo sheet"):
            self.assertIn(text, page.text)
        self.assertIn('action="/my/documents/other"', page.text)
        self.assertIn(f'data-src="/my/documents/file/application/{self.license_doc.id}"', page.text)
        thumb = self.url_open(f"/my/documents/file/other/{image.id}?thumb=1")
        self.assertEqual(thumb.status_code, 200)
        self.assertTrue(thumb.headers["Content-Type"].startswith("image/"))
        self.assertEqual(self.url_open(f"/my/documents/file/other/{other.id}").status_code, 404)

        response = self.url_open("/my/documents/other", data={
            "csrf_token": http.Request.csrf_token(self),
            "description": "Insurance",
        }, files={"file": ("coi.pdf", PDF, "application/pdf")}, allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn("done=document", response.headers["Location"])
        self.assertTrue(self.env["int.dealer.document"].search([("partner_id", "=", self.dealer.id), ("name", "=", "Insurance")]))

    def test_upload_link_page(self):
        lead = self.env["crm.lead"].create({"name": "Link page", "email_from": "linkpage@example.com", "company_id": self.company.id})
        request = self.env["int.dealer.document"].with_user(self.manager).create({"name": "Site Photo", "lead_id": lead.id})
        url = f"/dealer-documents/upload/{request.id}/{request.sudo().access_token}"
        self.authenticate(None, None)
        self.assertIn("isn't valid", self.url_open(f"/dealer-documents/upload/{request.id}/nope").text)
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Site Photo", page.text)
        response = self.url_open(url, data={"csrf_token": http.Request.csrf_token(self)},
                                 files={"file": ("site.png", PNG, "image/png")})
        self.assertIn("Thanks, we", response.text)
        self.env.invalidate_all()
        self.assertEqual(request.status, "received")
        self.assertIn("site.png", lead.int_document_ids.mapped("name"))

