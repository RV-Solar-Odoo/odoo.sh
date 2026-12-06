from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPortalCredit(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.currency = cls.company.currency_id
        public = cls.env.ref("base.public_user").partner_id.commercial_partner_id
        cls.public_pl = public.with_company(cls.company).property_product_pricelist
        if not cls.public_pl:
            cls.public_pl = cls.env["product.pricelist"].create({"name": "Credit Public"})
            public.with_company(cls.company).specific_property_product_pricelist = cls.public_pl
        cls.dealer_pl = cls.env["product.pricelist"].create({"name": "Credit Dealer"})

    def _partner(self, name, **extra):
        values = {"name": name, "company_id": self.company.id}
        values.update(extra)
        return self.env["res.partner"].create(values)

    def _portal_user(self, partner, login, role):
        partner.sudo().int_portal_role = role
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "name": partner.name,
            "login": login,
            "email": login,
            "partner_id": partner.id,
            "company_id": self.company.id,
            "company_ids": [Command.set([self.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])],
        })

    def _dealer(self, partner):
        partner.with_company(self.company).sudo().specific_property_product_pricelist = self.dealer_pl
        return partner

    def _limit(self, partner, amount):
        partner.with_company(self.company).sudo().credit_limit = amount

    def test_credit_figures_match_the_stated_rules(self):
        Users = self.env["res.users"]
        under = Users._int_portal_credit_figures(50, 0, 100, self.currency)
        self.assertEqual(under["level"], "ok")
        self.assertEqual(under["available"], 50)
        near = Users._int_portal_credit_figures(80, 0, 100, self.currency)
        self.assertEqual(near["level"], "warn")
        over = Users._int_portal_credit_figures(80, 30, 100, self.currency)
        self.assertEqual(over["used"], 110)
        self.assertEqual(over["available"], 0)
        self.assertEqual(over["over"], 10)
        self.assertEqual(over["level"], "over")
        self.assertEqual(over["percent"], 100)
        balance = Users._int_portal_credit_figures(-30, 10, 100, self.currency)
        self.assertEqual(balance["credit_on_account"], 30)
        self.assertEqual(balance["used"], 10)
        self.assertEqual(balance["available"], 90)

    def test_credit_card_follows_the_role_and_the_company_switch(self):
        self.company.account_use_credit_limit = True
        dealer = self._dealer(self._partner("Credit Dealer Co", is_company=True))
        self._limit(dealer, 1000)
        owner = self._portal_user(dealer, "owner-credit-portal@example.com", "owner")
        self.assertTrue(owner._int_portal_credit())
        accountant = self._partner("Credit Accountant", parent_id=dealer.id, email="acct-credit-portal@example.com")
        accountant_user = self._portal_user(accountant, "acct-credit-portal@example.com", "accountant")
        self.assertTrue(accountant_user._int_portal_credit())
        buyer = self._partner("Credit Buyer", parent_id=dealer.id, email="buyer-credit-portal@example.com")
        buyer_user = self._portal_user(buyer, "buyer-credit-portal@example.com", "buyer")
        self.assertTrue(buyer_user._int_portal_credit())
        viewer = self._partner("Credit Viewer", parent_id=dealer.id, email="viewer-credit-portal@example.com")
        viewer_user = self._portal_user(viewer, "viewer-credit-portal@example.com", "viewer")
        self.assertFalse(viewer_user._int_portal_credit())
        self._limit(dealer, 0)
        self.assertFalse(owner._int_portal_credit())
        self._limit(dealer, 1000)
        self.company.account_use_credit_limit = False
        self.assertFalse(owner._int_portal_credit())

    def test_credit_card_is_for_dealer_companies_only(self):
        self.company.account_use_credit_limit = True
        retail = self._partner("Credit Retail Co", is_company=True)
        retail.with_company(self.company).sudo().specific_property_product_pricelist = self.public_pl
        self._limit(retail, 1000)
        user = self._portal_user(retail, "retail-credit-portal@example.com", "owner")
        self.assertFalse(user._int_portal_credit())
        self._dealer(retail)
        self.assertTrue(user._int_portal_credit())

    def test_bar_levels_at_the_thresholds(self):
        figures = self.env["res.users"]._int_portal_credit_figures
        self.assertEqual(figures(749, 0, 1000, self.currency)["level"], "ok")
        self.assertEqual(figures(750, 0, 1000, self.currency)["level"], "warn")
        self.assertEqual(figures(900, 0, 1000, self.currency)["level"], "warn")
        self.assertEqual(figures(901, 0, 1000, self.currency)["level"], "over")
        self.assertEqual(figures(1200, 0, 1000, self.currency)["over"], 200)

    def test_internal_user_can_see_credit_whatever_the_role(self):
        self.company.account_use_credit_limit = True
        partner = self._partner("Staff Credit")
        self._limit(partner, 500)
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Staff Credit",
            "login": "staff-credit-portal@example.com",
            "email": "staff-credit-portal@example.com",
            "partner_id": partner.id,
            "company_id": self.company.id,
            "company_ids": [Command.set([self.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        partner.sudo().int_portal_role = "buyer"
        self.assertTrue(user._int_portal_credit())

    def test_credit_matches_an_open_invoice_and_an_uninvoiced_order(self):
        self.company.account_use_credit_limit = True
        partner = self._dealer(self._partner("Invoiced Dealer", is_company=True))
        self._limit(partner, 1000)
        user = self._portal_user(partner, "invoiced-dealer-portal@example.com", "owner")
        income = self.env["account.account"].search([
            ("account_type", "=", "income"),
            ("company_ids", "in", self.company.id),
        ], limit=1)
        if not income:
            income = self.env["account.account"].search([
                ("account_type", "=", "income"),
            ], limit=1)
        self.assertTrue(income)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "name": "Open invoice",
                "quantity": 1,
                "price_unit": 40,
                "account_id": income.id,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        product = self.env["product.product"].create({
            "name": "Uninvoiced portal service",
            "type": "service",
            "list_price": 25,
            "invoice_policy": "order",
            "taxes_id": [Command.clear()],
        })
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 1,
                "price_unit": 25,
            })],
        })
        order.action_confirm()
        info = user._int_portal_credit()
        commercial = partner.with_company(self.company).sudo()
        self.assertGreater(commercial.credit, 0)
        self.assertGreater(commercial.credit_to_invoice, 0)
        self.assertAlmostEqual(info["used"], commercial.credit + commercial.credit_to_invoice, places=2)
        self.assertAlmostEqual(info["limit"], commercial.credit_limit, places=2)

    def _opened_days_ago(self, partner, days):
        when = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        self.env.cr.execute("UPDATE res_partner SET create_date = %s WHERE id = %s", (when, partner.id))
        partner.invalidate_recordset(["create_date"])

    def test_interest_card_replaces_credit_when_there_is_no_limit(self):
        self.company.account_use_credit_limit = True
        dealer = self._dealer(self._partner("Interest Dealer Co", is_company=True))
        owner = self._portal_user(dealer, "owner-interest@example.com", "owner")
        accountant = self._portal_user(
            self._partner("Interest Accountant", parent_id=dealer.id), "acct-interest@example.com", "accountant",
        )
        buyer = self._portal_user(
            self._partner("Interest Buyer", parent_id=dealer.id), "buyer-interest@example.com", "buyer",
        )
        viewer = self._portal_user(
            self._partner("Interest Viewer", parent_id=dealer.id), "viewer-interest@example.com", "viewer",
        )
        for user in (owner, accountant, buyer):
            self.assertFalse(user._int_portal_credit())
            self.assertTrue(user._int_portal_credit_interest())
        self.assertFalse(viewer._int_portal_credit_interest())
        # With a limit the credit card shows instead.
        self._limit(dealer, 1000)
        self.assertTrue(owner._int_portal_credit())
        self.assertFalse(owner._int_portal_credit_interest())
        # Company not using credit limits: neither card, as today.
        self._limit(dealer, 0)
        self.company.account_use_credit_limit = False
        self.assertFalse(owner._int_portal_credit_interest())

    def test_interest_card_is_for_dealers_not_staff_or_retail(self):
        self.company.account_use_credit_limit = True
        retail = self._partner("Interest Retail Co", is_company=True)
        retail.with_company(self.company).sudo().specific_property_product_pricelist = self.public_pl
        user = self._portal_user(retail, "retail-interest@example.com", "owner")
        self.assertFalse(user._int_portal_credit_interest())
        staff = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Interest Staff", "login": "staff-interest@example.com",
            "company_id": self.company.id, "company_ids": [Command.set([self.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        self.assertFalse(staff._int_portal_credit_interest())

    def test_interest_progress_counts_days_and_confirmed_orders(self):
        self.company.account_use_credit_limit = True
        dealer = self._dealer(self._partner("Interest Progress Co", is_company=True))
        owner = self._portal_user(dealer, "owner-progress@example.com", "owner")
        self._opened_days_ago(dealer, 47)
        product = self.env["product.product"].create({"name": "Interest Widget", "list_price": 10})

        def order(confirm=True, partner=dealer):
            sale = self.env["sale.order"].create({
                "partner_id": partner.id,
                "company_id": self.company.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1})],
            })
            if confirm:
                sale.action_confirm()
            return sale

        for _i in range(5):
            order()
        order(confirm=False)  # a quotation doesn't count
        order()._action_cancel()  # nor a cancelled order
        order(partner=self._partner("Interest Buyer Contact", parent_id=dealer.id))  # a contact's order does
        order(partner=self._partner("Someone Else Co", is_company=True))
        info = owner._int_portal_credit_interest()
        # The user's timezone can put "today" a day either side of the UTC create date.
        self.assertAlmostEqual(info["days"], 47, delta=1)
        self.assertFalse(info["days_met"])
        self.assertAlmostEqual(info["days_percent"], 52, delta=2)
        self.assertEqual(info["orders"], 6)
        self.assertEqual(info["orders_percent"], 60)
        self.assertFalse(info["orders_met"])
        self._opened_days_ago(dealer, 120)
        for _i in range(4):
            order()
        info = owner._int_portal_credit_interest()
        self.assertTrue(info["days_met"])
        self.assertEqual(info["days_percent"], 100)
        self.assertEqual(info["orders"], 10)
        self.assertTrue(info["orders_met"])

    def test_interest_card_renders_progress(self):
        self.company.account_use_credit_limit = True
        dealer = self._dealer(self._partner("Interest Render Co", is_company=True))
        owner = self._portal_user(dealer, "owner-render@example.com", "owner")
        self._opened_days_ago(dealer, 30)
        # minimal_qcontext keeps ir.qweb from replacing `request` with the (unbound) real one.
        html = str(self.env["ir.qweb"].with_user(owner)._render(
            "int_account_customizations.portal_credit_card", {"request": _FakeRequest(owner)},
            minimal_qcontext=True,
        ))
        self.assertIn("Interested in credit and terms?", html)
        self.assertRegex(html, r"\b(29|30|31) of 90 days")
        self.assertIn("0 of 10 orders", html)
        self.assertIn("Contact your sales rep to apply.", html)
        self.assertNotIn("Limit", html)


class _FakeRequest:
    """Only what portal_credit_card reads: request.env.user."""

    def __init__(self, user):
        self.env = user.env(user=user)
