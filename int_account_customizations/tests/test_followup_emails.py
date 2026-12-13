from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

from .test_invoice_statuses import InvoiceMixin

TEMPLATES = (
    "mail_template_followup_due",
    "mail_template_followup_past_due",
    "mail_template_followup_reminder",
    "mail_template_followup_final",
)


@tagged("post_install", "-at_install")
class TestFollowupEmails(InvoiceMixin, TransactionCase):
    """SPEC decision 77: payment reminder emails for Accounting → Follow-up Levels."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        today = fields.Date.context_today(cls.env.user)
        cls.net_10th = cls.env.ref("int_account_customizations.payment_term_net_10th")
        cls.net_30 = cls.env["account.payment.term"].create({
            "name": "Reminder Test Net 30",
            "line_ids": [Command.create({"value": "percent", "value_amount": 100.0, "nb_days": 30})],
        })
        cls.dealer = cls.env["res.partner"].create({
            "name": "Reminder Solar Co", "is_company": True, "email": "ap@reminder.example.com",
        })
        cls.overdue = cls._invoice(cls.dealer, today - timedelta(days=6), amount=150.0)
        cls.due_today = cls._invoice(cls.dealer, today, amount=50.0)
        cls.later = cls._invoice(cls.dealer, today + timedelta(days=20), amount=999.0)
        cls.paid = cls._invoice(cls.dealer, today - timedelta(days=6), amount=777.0)
        cls._pay(cls.paid)
        cls.other = cls.env["res.partner"].create({"name": "Thirty Day Co", "is_company": True})
        cls._invoice(cls.other, today - timedelta(days=6), amount=80.0)
        # Terms set after the invoices, so Odoo doesn't recompute the due dates above.
        cls.dealer.with_company(cls.env.company).property_payment_term_id = cls.net_10th
        cls.other.with_company(cls.env.company).property_payment_term_id = cls.net_30

    def _render(self, xmlid, partner):
        template = self.env.ref(f"int_account_customizations.{xmlid}")
        body = template._render_field("body_html", partner.ids)[partner.id]
        subject = template._render_field("subject", partner.ids)[partner.id]
        return str(body), subject

    def test_lists_what_is_due_with_total_and_links(self):
        self.assertEqual(self.dealer._int_followup_invoices(), self.overdue | self.due_today)
        for xmlid in TEMPLATES:
            body, subject = self._render(xmlid, self.dealer)
            self.assertIn(self.env.company.name, subject)
            self.assertIn("Reminder Solar Co", body)
            self.assertIn(self.overdue.name, body)
            self.assertIn(self.due_today.name, body)
            self.assertNotIn(self.later.name, body, "not due yet")
            self.assertNotIn(self.paid.name, body, "already paid")
            self.assertIn("200.00", body)  # 150 + 50
            self.assertIn(f"/my/invoices/pay?invoice_ids={self.overdue.id}-{self.due_today.id}", body)
            self.assertIn("/my/invoices", body)
            self.assertIn("Pay Now", body)
            self.assertIn("access_token=", body)

    def test_interest_only_on_net_10th(self):
        self.assertTrue(self.dealer._int_followup_on_net_10th())
        self.assertFalse(self.other._int_followup_on_net_10th())
        reminder, _subject = self._render("mail_template_followup_reminder", self.dealer)
        final, _subject = self._render("mail_template_followup_final", self.dealer)
        self.assertIn("1.5% late fee is charged on the 11th of each month", reminder)
        self.assertIn("1.5% late fee will be charged", final)
        for xmlid in TEMPLATES:
            body, _subject = self._render(xmlid, self.other)
            self.assertNotIn("1.5%", body, xmlid)
            self.assertIn("80.00", body)
        for xmlid in ("mail_template_followup_due", "mail_template_followup_past_due"):
            self.assertNotIn("1.5%", self._render(xmlid, self.dealer)[0], xmlid)

    def test_greets_a_person_with_their_company(self):
        person = self.env["res.partner"].create({"name": "Jane Buyer", "parent_id": self.dealer.id})
        self.assertEqual(person._int_followup_greeting(), "Jane Buyer (Reminder Solar Co)")
        self.assertEqual(self.dealer._int_followup_greeting(), "Reminder Solar Co")
        body, _subject = self._render("mail_template_followup_past_due", person)
        self.assertIn(self.overdue.name, body)  # the company's invoices
