from datetime import date

from freezegun import freeze_time

from odoo.tests import TransactionCase, tagged

from .test_invoice_statuses import InvoiceMixin


@tagged("post_install", "-at_install")
class TestStatements(InvoiceMixin, TransactionCase):
    """SPEC decision 81: a statement of all open invoices on the 1st, for customers on terms."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        net_10th = cls.env.ref("int_account_customizations.payment_term_net_10th")
        immediate = cls.env.ref("account.account_payment_term_immediate")
        cls.dealer = cls.env["res.partner"].create({
            "name": "Statement Solar", "is_company": True, "email": "ap@statement.example.com",
        })
        cls.past_due = cls._invoice(cls.dealer, date(2026, 11, 10), amount=100.0)
        cls.due = cls._invoice(cls.dealer, date(2026, 12, 10), amount=200.0)
        cls.later = cls._invoice(cls.dealer, date(2027, 1, 10), amount=300.0)
        cls.paid = cls._invoice(cls.dealer, date(2026, 12, 10), amount=50.0)
        cls._pay(cls.paid)
        cls.card = cls.env["res.partner"].create({
            "name": "Card Only Co", "is_company": True, "email": "ap@cardonly.example.com",
        })
        cls._invoice(cls.card, date(2026, 12, 10), amount=80.0)
        cls.settled = cls.env["res.partner"].create({
            "name": "Settled Co", "is_company": True, "email": "ap@settled.example.com",
        })
        # Terms set after the invoices, so Odoo doesn't recompute the due dates above.
        for partner, term in ((cls.dealer, net_10th), (cls.card, immediate), (cls.settled, net_10th)):
            partner.with_company(cls.company).property_payment_term_id = term

    def _mails(self, partner):
        return self.env["mail.mail"].search([("recipient_ids", "in", partner.id)])

    def test_statement_lists_every_open_invoice(self):
        with freeze_time("2026-12-01"):
            self.company._int_send_statements(date(2026, 12, 1))
        mail = self._mails(self.dealer)
        self.assertEqual(len(mail), 1)
        self.assertIn("December 2026", mail.subject)
        for invoice in self.past_due | self.due | self.later:
            self.assertIn(invoice.name, mail.body_html)
        self.assertNotIn(self.paid.name, mail.body_html)
        self.assertIn("Pay All", mail.body_html)
        self.assertIn("Past due", mail.body_html)
        self.assertIn("600.00", mail.body_html, "Balance of all three")
        self.assertIn("can't be placed on account credit", mail.body_html)
        self.assertFalse(self._mails(self.card), "Pays straight away: no statement")
        self.assertFalse(self._mails(self.settled), "Nothing open: no statement")

    def test_sent_once_a_month_from_the_1st(self):
        self.company.int_statement_active = True
        self.company.int_statement_last_run = False
        with freeze_time("2026-11-30"):
            self.env["res.company"]._int_cron_statements()
        self.assertFalse(self._mails(self.dealer))
        with freeze_time("2026-12-01"):
            self.env["res.company"]._int_cron_statements()
            self.env["res.company"]._int_cron_statements()
        self.assertEqual(len(self._mails(self.dealer)), 1, "One statement, even if the check runs twice")
        with freeze_time("2026-12-02"):
            self.env["res.company"]._int_cron_statements()
        self.assertEqual(len(self._mails(self.dealer)), 1)

    def test_turning_it_on_waits_for_the_next_1st(self):
        self.company.int_statement_active = False
        with freeze_time("2026-12-02"):
            self.company.int_statement_active = True
            self.assertEqual(self.company.int_statement_last_run, date(2026, 12, 2))
            self.env["res.company"]._int_cron_statements()
        self.assertFalse(self._mails(self.dealer))
