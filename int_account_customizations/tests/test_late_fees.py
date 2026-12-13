from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import format_date

from .test_invoice_statuses import InvoiceMixin

FEE_DAY = date(2026, 12, 11)


@tagged("post_install", "-at_install")
class TestLateFees(InvoiceMixin, TransactionCase):
    """SPEC decision 79: Net 10th reminder on the 7th, one late fee on the 11th."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.int_late_fee_percent = 1.5
        cls.net_10th = cls.env.ref("int_account_customizations.payment_term_net_10th")
        cls.net_30 = cls.env["account.payment.term"].create({
            "name": "Late Fee Test Net 30",
            "line_ids": [Command.create({"value": "percent", "value_amount": 100.0, "nb_days": 30})],
        })
        cls.dealer = cls.env["res.partner"].create({
            "name": "Late Fee Solar", "is_company": True, "email": "ap@latefee.example.com",
        })
        cls.dec = cls._invoice(cls.dealer, date(2026, 12, 10), amount=300.0)
        cls.nov = cls._invoice(cls.dealer, date(2026, 11, 10), amount=100.0)
        cls.jan = cls._invoice(cls.dealer, date(2027, 1, 10), amount=999.0)
        cls.small = cls.env["res.partner"].create({"name": "Small Balance Co", "is_company": True})
        cls._invoice(cls.small, date(2026, 12, 10), amount=50.0)  # 0.75: under the $1 minimum
        cls.thirty = cls.env["res.partner"].create({"name": "Thirty Day Co", "is_company": True})
        cls._invoice(cls.thirty, date(2026, 11, 1), amount=500.0)
        # Terms set after the invoices, so Odoo doesn't recompute the due dates above.
        for partner, term in ((cls.dealer, cls.net_10th), (cls.small, cls.net_10th), (cls.thirty, cls.net_30)):
            partner.with_company(cls.company).property_payment_term_id = term

    def _fees(self, partners=None):
        """Late fees for this test's customers only: the database may hold real Net 10th
        customers with past-due invoices, and the run charges them too."""
        partners = partners or (self.dealer | self.small | self.thirty)
        return self.env["account.move"].search([
            ("int_is_late_fee", "=", True),
            ("company_id", "=", self.company.id),
            ("commercial_partner_id", "in", partners.ids),
        ])

    def _post(self, day):
        self.company._int_post_late_fees(day)
        return self._fees().filtered(lambda move: move.invoice_date == day)

    def test_one_fee_on_the_past_due_balance(self):
        fees = self._post(FEE_DAY)
        self.assertEqual(fees.commercial_partner_id, self.dealer, "Net 10th only, and over the $1 minimum")
        self.assertEqual(fees.state, "posted")
        self.assertAlmostEqual(fees.amount_total, 6.0)  # 1.5% of 300 + 100; January isn't due yet
        self.assertFalse(fees.invoice_line_ids.tax_ids)
        self.assertEqual(fees.invoice_line_ids.product_id, self.env["res.company"]._int_late_fee_product())
        self.assertEqual(fees.invoice_date_due, FEE_DAY, "Due right away")
        self.assertEqual(fees.int_late_fee_month, date(2026, 12, 1))
        self.assertIn("1.5%", fees.invoice_line_ids.name)
        self.assertIn(self.nov.name, str(fees.narration))
        self.assertIn(self.dec.name, str(fees.narration))
        # Once a month: running again the same month charges nothing.
        self.assertFalse(self._post(date(2026, 12, 14)))
        # Next month the fee itself isn't charged again; the invoices still unpaid are.
        january = self._post(date(2027, 1, 11))
        self.assertAlmostEqual(january.amount_total, self.company.currency_id.round((300 + 100 + 999) * 0.015))

    def test_a_cancelled_fee_can_be_charged_again(self):
        fee = self._post(FEE_DAY)
        try:
            fee.button_draft()
        except UserError:
            self.skipTest("This database locks posted invoices; can't reset one to draft here.")
        fee.button_cancel()
        self.assertEqual(len(self._post(FEE_DAY).filtered(lambda move: move.state == "posted")), 1)

    def test_unpaid_fee_stops_ordering_on_account_until_paid(self):
        self.assertTrue(self.dealer._int_has_overdue_invoice(self.company))
        fee = self._post(FEE_DAY)
        for invoice in self.dec | self.nov:
            self._pay(invoice)
        with freeze_time(FEE_DAY):
            self.assertTrue(self.dealer._int_has_overdue_invoice(self.company), "The fee is unpaid")
            self._pay(fee)
            self.assertFalse(self.dealer._int_has_overdue_invoice(self.company), "All paid: on account again")

    def test_turning_it_on_waits_for_the_next_month(self):
        with freeze_time("2026-12-13"):
            self.company.int_late_fee_active = True
            self.assertEqual(self.company.int_late_fee_last_run, date(2026, 12, 13))
            self.env["res.company"]._int_cron_late_fees()
        self.assertFalse(self._fees())

    def test_daily_check_runs_the_7th_and_the_11th_once(self):
        self.company.int_late_fee_active = True
        self.company.write({"int_late_fee_last_run": False, "int_due_reminder_last_run": False})
        Mail = self.env["mail.mail"]
        with freeze_time("2026-12-06"):
            self.env["res.company"]._int_cron_late_fees()
        self.assertFalse(Mail.search([("email_to", "ilike", "latefee.example.com")]) |
                         Mail.search([("recipient_ids", "in", self.dealer.id)]))
        with freeze_time("2026-12-07"):
            self.env["res.company"]._int_cron_late_fees()
            self.env["res.company"]._int_cron_late_fees()
        mails = Mail.search([("recipient_ids", "in", self.dealer.id)])
        self.assertEqual(len(mails), 1, "One reminder, even if the check runs twice")
        self.assertIn(format_date(self.env, date(2026, 12, 10)), mails.subject)
        self.assertIn(self.dec.name, mails.body_html)
        self.assertIn(self.nov.name, mails.body_html, "Already past due: listed too")
        self.assertNotIn(self.jan.name, mails.body_html)
        self.assertIn("late fee", mails.body_html)
        self.assertIn("account credit", mails.body_html)
        self.assertFalse(self._fees())
        with freeze_time("2026-12-11"):
            self.env["res.company"]._int_cron_late_fees()
            self.env["res.company"]._int_cron_late_fees()
        self.assertEqual(len(self._fees()), 1)

    def test_reminder_after_the_10th_points_at_next_month(self):
        with freeze_time("2026-12-13"):
            self.assertEqual(self.dealer._int_due_reminder_date(), date(2027, 1, 10))
            self.assertEqual(self.dealer._int_due_reminder_invoices(), self.nov | self.dec | self.jan)
        with freeze_time("2026-12-07"):
            self.assertEqual(self.dealer._int_due_reminder_date(), date(2026, 12, 10))

    def test_past_due_emails_say_late_fee_on_the_11th(self):
        template = self.env.ref("int_account_customizations.mail_template_followup_reminder")
        body = str(template._render_field("body_html", self.dealer.ids)[self.dealer.id])
        self.assertIn("1.5% late fee is charged on the 11th", body)
        self.assertIn("can't be placed on account credit", body)
        self.assertNotIn("interest", body)

    def test_fee_and_charged_invoices_point_at_each_other(self):
        fee = self._post(FEE_DAY)
        self.assertEqual(fee.int_late_fee_charged_ids, self.nov | self.dec)
        self.assertAlmostEqual(fee.int_late_fee_base, 400.0)
        self.assertIn("1.5% of", fee._int_late_fee_summary())
        self.assertIn("400.00", fee._int_late_fee_summary())
        self.assertEqual(self.dec._int_posted_late_fees(), fee)
        self.assertFalse(self.jan._int_posted_late_fees())
        self.assertEqual(self.dec._int_late_fee_summary(), "")

    def test_notice_lists_what_to_pay_until_the_fee_is_paid(self):
        self.assertFalse(self.dealer._int_late_fee_notice(self.company), "No fee yet")
        fee = self._post(FEE_DAY)
        with freeze_time("2026-12-13"):
            notice = self.dealer._int_late_fee_notice(self.company)
            self.assertEqual(notice["fees"], fee)
            self.assertIn("6.00", notice["fee_total"])
            pay = {int(i) for i in notice["pay_ids"].split("-")}
            self.assertEqual(pay, set((self.nov | self.dec | fee).ids), "Past due and the fee; not January")
            self._pay(fee)
            self.assertFalse(self.dealer._int_late_fee_notice(self.company))

    def test_pay_links_with_several_invoices_are_read(self):
        """The notice and the reminder emails send invoice_ids=12-15-18; the list sends one per tick."""
        from odoo.addons.int_account_customizations.controllers.portal import _int_parse_ids
        self.assertEqual(_int_parse_ids(["12-15-18"]), [12, 15, 18])
        self.assertEqual(_int_parse_ids(["12", "15"]), [12, 15])
        self.assertEqual(_int_parse_ids("12-15,15"), [12, 15])
        self.assertEqual(_int_parse_ids(["x-3", ""]), [3])


@tagged("post_install", "-at_install")
class TestCreditAfterPayment(InvoiceMixin, TransactionCase):
    """A paid invoice stops using credit straight away, even while it's In Payment (paid, waiting
    for the bank match), which Odoo 19 still counts in the customer's receivable."""

    def test_paid_invoice_frees_credit_before_the_bank_match(self):
        dealer = self.env["res.partner"].create({"name": "Credit Free Co", "is_company": True})
        paid = self._invoice(dealer, date(2026, 12, 10), amount=100.0)
        self._invoice(dealer, date(2026, 12, 10), amount=50.0)
        self._pay(paid)
        self.assertIn(paid.payment_state, ("paid", "in_payment"))
        self.assertAlmostEqual(dealer._int_credit_receivable(self.env.company), 50.0)

    def test_paid_invoice_has_no_pay_now(self):
        self.env["ir.config_parameter"].sudo().set_param("account_payment.enable_portal_payment", True)
        dealer = self.env["res.partner"].create({"name": "Pay Now Co", "is_company": True})
        paid = self._invoice(dealer, date(2026, 12, 10), amount=100.0)
        unpaid = self._invoice(dealer, date(2026, 12, 10), amount=50.0)
        self.assertTrue(paid._has_to_be_paid())
        self._pay(paid)
        self.assertFalse(paid._has_to_be_paid(), "Paid or In Payment: no Pay Now")
        self.assertTrue(unpaid._has_to_be_paid())
