import json
from datetime import date

from odoo import Command
from odoo.fields import Domain
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.int_contacts_customizations.models.res_users import INT_PORTAL_PERMISSIONS

# A fixed "today" so the month boundaries in the rules don't depend on when the build runs.
TODAY = date(2026, 11, 5)


class InvoiceMixin:

    @classmethod
    def _income(cls):
        domain = [("account_type", "=", "income")]
        return cls.env["account.account"].search(domain + [("company_ids", "in", cls.env.company.id)], limit=1) \
            or cls.env["account.account"].search(domain, limit=1)

    @classmethod
    def _invoice(cls, partner, due, amount=100.0, move_type="out_invoice"):
        invoice = cls.env["account.move"].create({
            "move_type": move_type,
            "partner_id": partner.id,
            "invoice_date": date(2026, 10, 15),
            "invoice_date_due": due,
            "invoice_line_ids": [Command.create({
                "name": "Status test line",
                "quantity": 1,
                "price_unit": amount,
                "account_id": cls._income().id,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        return invoice

    @classmethod
    def _pay(cls, invoice):
        cls.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        ).create({})._create_payments()


@tagged("post_install", "-at_install")
class TestInvoiceStatuses(InvoiceMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dealer = cls.env["res.partner"].create({"name": "Status Dealer", "is_company": True})
        cls.overdue = cls._invoice(cls.dealer, date(2026, 11, 4))
        cls.due_now = cls._invoice(cls.dealer, date(2026, 11, 10))
        cls.due_today = cls._invoice(cls.dealer, TODAY)
        cls.unpaid = cls._invoice(cls.dealer, date(2026, 12, 10))
        cls.paid = cls._invoice(cls.dealer, date(2026, 11, 10))
        cls._pay(cls.paid)
        cls.credit = cls._invoice(cls.dealer, date(2026, 10, 15), amount=20.0, move_type="out_refund")
        cls.all = cls.overdue | cls.due_now | cls.due_today | cls.unpaid | cls.paid | cls.credit

    def test_status_follows_net_10th(self):
        """Due Now from the 1st of the month it's due, Overdue the day after the due date."""
        self.assertEqual(self.overdue._int_portal_status(TODAY), "overdue")
        self.assertEqual(self.due_now._int_portal_status(TODAY), "due_now")
        self.assertEqual(self.due_today._int_portal_status(TODAY), "due_now")
        self.assertEqual(self.unpaid._int_portal_status(TODAY), "unpaid")
        self.assertEqual(self.paid._int_portal_status(TODAY), "paid")
        self.assertEqual(self.credit._int_portal_status(TODAY), "credit")
        # An invoice due on the 10th: Unpaid on Oct 31, Due Now on Nov 1 and the 10th, Overdue on the 11th.
        self.assertEqual(self.due_now._int_portal_status(date(2026, 10, 31)), "unpaid")
        self.assertEqual(self.due_now._int_portal_status(date(2026, 11, 1)), "due_now")
        self.assertEqual(self.due_now._int_portal_status(date(2026, 11, 10)), "due_now")
        self.assertEqual(self.due_now._int_portal_status(date(2026, 11, 11)), "overdue")

    def test_filters_match_the_statuses(self):
        Move = self.env["account.move"]
        for status in ("overdue", "due_now", "unpaid", "credit", "paid"):
            found = Move.search(Domain("id", "in", self.all.ids) & Move._int_portal_status_domain(status, TODAY))
            expected = self.all.filtered(lambda move, s=status: move._int_portal_status(TODAY) == s)
            self.assertEqual(found, expected, status)

    def test_sort_puts_overdue_first_and_paid_last(self):
        ordered = self.all.sorted(lambda move: move._int_portal_sort_key(TODAY))
        self.assertEqual(
            [move._int_portal_status(TODAY) for move in ordered],
            ["overdue", "due_now", "due_now", "unpaid", "credit", "paid"],
        )
        # Oldest due date first within a status.
        self.assertEqual(ordered[1], self.due_today)

    def test_only_open_invoices_can_be_ticked(self):
        self.assertTrue(self.overdue._int_can_batch_pay(TODAY))
        self.assertTrue(self.due_now._int_can_batch_pay(TODAY))
        self.assertTrue(self.unpaid._int_can_batch_pay(TODAY))
        self.assertFalse(self.paid._int_can_batch_pay(TODAY))
        self.assertFalse(self.credit._int_can_batch_pay(TODAY))

    def test_buyers_see_and_pay_invoices_and_see_credit(self):
        for permission in ("view_invoices", "make_payments", "view_credit", "view_store_credit"):
            self.assertIn("buyer", INT_PORTAL_PERMISSIONS[permission], permission)
        self.assertNotIn("viewer", INT_PORTAL_PERMISSIONS["view_invoices"])

    def test_invoice_list_has_the_status_badges_and_pay_selected(self):
        arch = self.env.ref("account.portal_my_invoices").get_combined_arch()
        self.assertIn("int_account_customizations.portal_invoice_status_badge", arch)
        self.assertIn("int_batch_pay_form", arch)
        self.assertIn("Pay Selected", arch)


@tagged("post_install", "-at_install")
class TestBatchPayRoutes(InvoiceMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.dealer = cls.env["res.partner"].create({"name": "Batch Dealer", "is_company": True})
        buyer = cls.env["res.partner"].create({
            "name": "Batch Buyer", "parent_id": cls.dealer.id, "email": "batch-buyer@example.com",
            "int_portal_role": "buyer",
        })
        cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Batch Buyer",
            "login": "batch-buyer@example.com",
            "password": "batch-buyer@example.com",
            "partner_id": buyer.id,
            "company_id": company.id,
            "company_ids": [Command.set([company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_portal").id])],
        })
        cls.first = cls._invoice(cls.dealer, date(2026, 11, 10), amount=120.0)
        cls.second = cls._invoice(cls.dealer, date(2026, 12, 10), amount=80.0)
        cls.paid = cls._invoice(cls.dealer, date(2026, 11, 10), amount=50.0)
        cls._pay(cls.paid)
        stranger = cls.env["res.partner"].create({"name": "Batch Stranger", "is_company": True})
        cls.foreign = cls._invoice(stranger, date(2026, 11, 10), amount=10.0)

    def _page(self, *invoices):
        query = "&".join(f"invoice_ids={invoice.id}" for invoice in invoices)
        return self.url_open(f"/my/invoices/pay?{query}")

    def test_buyer_sees_the_summary_with_the_full_balances(self):
        self.authenticate("batch-buyer@example.com", "batch-buyer@example.com")
        response = self._page(self.first, self.second)
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.first.name, response.text)
        self.assertIn(self.second.name, response.text)
        self.assertIn("200.00", response.text)
        self.assertIn("/my/invoices/pay/transaction/", response.text)

    def test_buyer_opens_the_invoice_list_in_every_sort_and_filter(self):
        """Portal users can't read payment transactions; the list must still render."""
        self.authenticate("batch-buyer@example.com", "batch-buyer@example.com")
        for query in ("", "?sortby=date", "?sortby=duedate", "?filterby=overdue_invoices",
                      "?filterby=due_now", "?filterby=unpaid", "?filterby=paid"):
            response = self.url_open(f"/my/invoices{query}")
            self.assertEqual(response.status_code, 200, query)
        response = self.url_open("/my/invoices")
        self.assertIn(self.first.name, response.text)
        self.assertIn("Pay Selected", response.text)
        self.assertNotIn(self.foreign.name, response.text)

    def test_paid_or_foreign_invoices_charge_nothing(self):
        self.authenticate("batch-buyer@example.com", "batch-buyer@example.com")
        for invoices in ((self.first, self.paid), (self.first, self.foreign)):
            response = self._page(*invoices)
            self.assertIn("were paid or changed", response.text)
            self.assertNotIn("/my/invoices/pay/transaction/", response.text)

    def test_transaction_refuses_a_changed_total(self):
        self.authenticate("batch-buyer@example.com", "batch-buyer@example.com")
        params = {
            "amount": 120.0, "provider_id": 1, "payment_method_id": 1, "token_id": None,
            "flow": "redirect", "tokenization_requested": False, "landing_route": "/my/invoices",
            "is_validation": False,
        }
        response = self.url_open(
            f"/my/invoices/pay/transaction/{self.first.id}-{self.second.id}",
            data=json.dumps({"jsonrpc": "2.0", "method": "call", "id": 1, "params": params}),
            headers={"Content-Type": "application/json"},
        )
        self.assertIn("has changed", response.text)
        self.assertFalse(self.env["payment.transaction"].search([("invoice_ids", "in", self.first.ids)]))
