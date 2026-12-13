import logging

from dateutil.relativedelta import relativedelta

from odoo import Command, api, fields, models
from odoo.tools import format_amount, format_date

from .account_move import INT_PAID_STATES, INT_PAYABLE_TYPES
from .followup import INT_NET_10TH_XMLID

_logger = logging.getLogger(__name__)

# Net 10th late fee and due-date reminder (SPEC decision 79).
# Invoices are due on the 10th. The reminder goes out on the 7th; on the 11th each Net 10th
# customer with a past-due balance gets one late-fee invoice for a percent of it.
INT_REMINDER_DAY = 7
INT_DUE_DAY = 10
INT_LATE_FEE_DAY = 11
# The daily check catches up for a few days if the server missed the exact day.
INT_CATCH_UP_DAYS = 4
INT_LATE_FEE_MINIMUM = 1.0
INT_LATE_FEE_PRODUCT_XMLID = "int_account_customizations.product_late_fee"


class ResCompany(models.Model):
    _inherit = "res.company"

    int_late_fee_active = fields.Boolean(
        string="Net 10th Late Fees",
        help="Email Net 10th customers on the 7th that payment is due on the 10th, and post "
             "a late-fee invoice on the 11th for any balance still past due.",
    )
    int_late_fee_percent = fields.Float(string="Late Fee (%)", default=1.5, digits=(16, 2))
    int_late_fee_last_run = fields.Date(readonly=True, copy=False)
    int_due_reminder_last_run = fields.Date(readonly=True, copy=False)

    def write(self, vals):
        # Turning it on starts with the next 7th and 11th, so it never charges for a month
        # that is already under way. Use the Settings buttons to run it by hand.
        if vals.get("int_late_fee_active"):
            turning_on = self.filtered(lambda company: not company.int_late_fee_active)
        else:
            turning_on = self.browse()
        result = super().write(vals)
        if turning_on:
            today = fields.Date.context_today(self)
            turning_on.sudo().write({"int_late_fee_last_run": today, "int_due_reminder_last_run": today})
        return result

    @api.model
    def _int_cron_late_fees(self):
        """Daily: the due-date reminder from the 7th, late fees from the 11th, once a month each."""
        today = fields.Date.context_today(self)
        for company in self.sudo().search([("int_late_fee_active", "=", True)]):
            company = company.with_company(company)
            reminder_day = today.replace(day=INT_REMINDER_DAY)
            if (
                INT_REMINDER_DAY <= today.day < INT_DUE_DAY
                and not (company.int_due_reminder_last_run and company.int_due_reminder_last_run >= reminder_day)
            ):
                company._int_send_due_reminders(today)
                company.int_due_reminder_last_run = today
            fee_day = today.replace(day=INT_LATE_FEE_DAY)
            if (
                INT_LATE_FEE_DAY <= today.day < INT_LATE_FEE_DAY + INT_CATCH_UP_DAYS
                and not (company.int_late_fee_last_run and company.int_late_fee_last_run >= fee_day)
            ):
                company._int_post_late_fees(today)
                company.int_late_fee_last_run = today

    def _int_net_10th_partners(self, partners):
        self.ensure_one()
        term = self.env.ref(INT_NET_10TH_XMLID, raise_if_not_found=False)
        if not term:
            return partners.browse()
        return partners.filtered(
            lambda partner: partner.with_company(self).property_payment_term_id == term
        )

    def _int_open_invoice_domain(self):
        self.ensure_one()
        return [
            ("company_id", "=", self.id),
            ("move_type", "in", INT_PAYABLE_TYPES),
            ("state", "=", "posted"),
            ("payment_state", "not in", INT_PAID_STATES),
            ("amount_residual", ">", 0),
        ]

    # ------------------------------------------------------------------ the 7th

    def _int_send_due_reminders(self, today):
        """Email each Net 10th customer with a balance due by the coming 10th. Returns the count."""
        self.ensure_one()
        company = self.sudo().with_company(self)
        due_by = company.env["res.partner"]._int_due_reminder_date(today)
        groups = company.env["account.move"]._read_group(
            company._int_open_invoice_domain() + [("invoice_date_due", "<=", due_by)],
            ["commercial_partner_id"],
        )
        customers = company._int_net_10th_partners(
            company.env["res.partner"].union(*(partner for (partner,) in groups))
        )
        template = company.env.ref("int_account_customizations.mail_template_due_reminder")
        sent = 0
        for customer in customers:
            recipient = customer.browse(customer.address_get(["invoice"])["invoice"])
            if not recipient.email:
                recipient = customer
            if not recipient.email:
                customer.message_post(
                    body=self.env._("No payment reminder sent: this customer has no email address."),
                    subtype_xmlid="mail.mt_note",
                )
                continue
            template.with_company(company).send_mail(recipient.id)
            customer.message_post(
                body=self.env._("Payment reminder emailed to %(email)s: payment due %(date)s.",
                                email=recipient.email, date=format_date(self.env, due_by)),
                subtype_xmlid="mail.mt_note",
            )
            sent += 1
        return sent

    # ------------------------------------------------------------------ the 11th

    def _int_post_late_fees(self, today, report=None):
        """One posted late-fee invoice per Net 10th customer (and currency) for the balance past
        due on ``today``. Late fees themselves aren't charged again. Skips a customer already
        charged this month. Returns the new invoices. ``report``, a list, collects why a
        customer with a past-due balance wasn't charged (for the Settings button)."""
        report = [] if report is None else report
        self.ensure_one()
        company = self.sudo().with_company(self)
        Move = company.env["account.move"]
        product = company._int_late_fee_product()
        immediate = company.env.ref("account.account_payment_term_immediate", raise_if_not_found=False)
        month = today.replace(day=1)
        percent = company.int_late_fee_percent or 0.0
        if percent <= 0:
            report.append(self.env._("The late fee percent is 0 for %(company)s.", company=company.name))
            return Move
        groups = Move._read_group(
            company._int_open_invoice_domain() + [
                ("invoice_date_due", "<", today),
                ("int_is_late_fee", "=", False),
            ],
            ["commercial_partner_id", "currency_id"],
            ["id:recordset"],
        )
        on_net_10th = company._int_net_10th_partners(
            company.env["res.partner"].union(*(partner for partner, _currency, _moves in groups))
        )
        fees = Move
        for partner, currency, invoices in groups:
            if partner not in on_net_10th:
                report.append(self.env._("%(name)s: not on Net 10th.", name=partner.name))
                continue
            if Move.search_count([
                ("company_id", "=", company.id),
                ("commercial_partner_id", "=", partner.id),
                ("currency_id", "=", currency.id),
                ("int_is_late_fee", "=", True),
                ("int_late_fee_month", "=", month),
                ("state", "!=", "cancel"),
            ], limit=1):
                report.append(self.env._("%(name)s: already charged this month.", name=partner.name))
                continue
            balance = sum(invoices.mapped("amount_residual"))
            amount = currency.round(balance * percent / 100.0)
            if currency.compare_amounts(amount, INT_LATE_FEE_MINIMUM) < 0:
                report.append(self.env._("%(name)s: fee under $1.", name=partner.name))
                continue
            invoices = invoices.sorted(lambda move: (move.invoice_date_due, move.id))
            label = self.env._(
                "Late fee: %(percent)s of %(balance)s past due on %(date)s",
                percent=company._int_late_fee_rate_label(),
                balance=format_amount(self.env, balance, currency),
                date=format_date(self.env, today),
            )
            try:
                with self.env.cr.savepoint():
                    fee = Move.create({
                        "move_type": "out_invoice",
                        "company_id": company.id,
                        "partner_id": partner.id,
                        "currency_id": currency.id,
                        "invoice_date": today,
                        "invoice_date_due": today,
                        "invoice_payment_term_id": immediate.id if immediate else False,
                        "invoice_origin": ", ".join(invoices.mapped("name"))[:250],
                        "int_is_late_fee": True,
                        "int_late_fee_month": month,
                        "int_late_fee_charged_ids": [Command.set(invoices.ids)],
                        "int_late_fee_base": balance,
                        "int_late_fee_percent": percent,
                        "invoice_line_ids": [Command.create({
                            "product_id": product.id,
                            "name": label,
                            "quantity": 1,
                            "price_unit": amount,
                            "tax_ids": [Command.clear()],
                        })],
                    })
                    fee.action_post()
            except Exception as exc:
                _logger.exception("Late fee for partner %s on company %s failed", partner.id, company.id)
                report.append(self.env._("%(name)s: couldn't post the late fee (%(error)s).",
                                         name=partner.name, error=str(exc)[:200]))
                continue
            fees |= fee
        return fees

    @api.model
    def _int_late_fee_product(self):
        """The Late Fee product, created the first time it's needed. Not in a data file:
        while this module loads, apps it doesn't depend on (eCommerce adds a required field
        to products) may not be loaded yet, and creating a product there fails.
        Set its Income Account if late fees should post to their own account."""
        product = self.env.ref(INT_LATE_FEE_PRODUCT_XMLID, raise_if_not_found=False)
        if product:
            return product.sudo()
        product = self.env["product.product"].sudo().create({
            "name": "Late Fee",
            "type": "service",
            "sale_ok": False,
            "purchase_ok": False,
            "list_price": 0.0,
            "default_code": "LATE-FEE",
            "company_id": False,
            "taxes_id": [Command.clear()],
            "supplier_taxes_id": [Command.clear()],
        })
        module, name = INT_LATE_FEE_PRODUCT_XMLID.split(".")
        self.env["ir.model.data"].sudo().create({
            "module": module, "name": name, "model": "product.product",
            "res_id": product.id, "noupdate": True,
        })
        return product

    def _int_late_fee_rate_label(self):
        self.ensure_one()
        percent = self.int_late_fee_percent or 0.0
        return ("%.2f" % percent).rstrip("0").rstrip(".") + "%"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    int_late_fee_active = fields.Boolean(related="company_id.int_late_fee_active", readonly=False)
    int_late_fee_percent = fields.Float(related="company_id.int_late_fee_percent", readonly=False)

    def _int_notify(self, message, sticky=False):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": message, "type": "warning" if sticky else "success", "sticky": sticky},
        }

    def action_int_send_due_reminders_now(self):
        """Testing: send the 7th's reminder today, for this company."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        sent = self.company_id._int_send_due_reminders(today)
        return self._int_notify(self.env._("Payment reminders sent: %(count)s.", count=sent))

    def action_int_post_late_fees_now(self):
        """Testing: post the 11th's late fees today, for the balance past due today. A customer
        already charged this month is skipped; cancel that late fee to charge again."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        report = []
        fees = self.company_id._int_post_late_fees(today, report)
        message = self.env._("Late-fee invoices posted: %(count)s.", count=len(fees))
        if report:
            message += " " + self.env._("Not charged:") + " " + " ".join(report[:10])
        return self._int_notify(message, sticky=bool(report))


class AccountMove(models.Model):
    _inherit = "account.move"

    int_is_late_fee = fields.Boolean(string="Late Fee", readonly=True, copy=False, index=True)
    int_late_fee_month = fields.Date(readonly=True, copy=False)
    # On a late fee: the past-due invoices it was charged on, their balance then, and the rate.
    int_late_fee_charged_ids = fields.Many2many(
        "account.move", "int_late_fee_charged_rel", "fee_id", "invoice_id",
        string="Charged On", readonly=True, copy=False,
    )
    # On a charged invoice: its late fees.
    int_late_fee_ids = fields.Many2many(
        "account.move", "int_late_fee_charged_rel", "invoice_id", "fee_id",
        string="Late Fees", readonly=True, copy=False,
    )
    int_late_fee_base = fields.Monetary(string="Past-Due Balance Charged", currency_field="currency_id",
                                        readonly=True, copy=False)
    int_late_fee_percent = fields.Float(string="Late Fee Rate (%)", readonly=True, copy=False)

    def _int_late_fee_summary(self):
        """'1.5% of $595.45 past due on Dec 11, 2026' for a late fee, else ''."""
        self.ensure_one()
        if not self.int_is_late_fee:
            return ""
        percent = ("%.2f" % (self.int_late_fee_percent or 0.0)).rstrip("0").rstrip(".") + "%"
        if not self.int_late_fee_base:
            return self.env._("Late fee on the past-due balance")
        return self.env._(
            "%(percent)s of %(balance)s past due on %(date)s",
            percent=percent,
            balance=format_amount(self.env, self.int_late_fee_base, self.currency_id),
            date=format_date(self.env, self.invoice_date),
        )

    def _int_posted_late_fees(self):
        """Posted late fees charged on this invoice, newest first."""
        self.ensure_one()
        return self.int_late_fee_ids.filtered(lambda fee: fee.state == "posted").sorted(
            lambda fee: (fee.invoice_date or fields.Date.today(), fee.id), reverse=True,
        )


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _int_due_reminder_date(self, today=None):
        """The coming 10th: this month's, or next month's once the 10th has passed."""
        today = today or fields.Date.context_today(self)
        due = today.replace(day=INT_DUE_DAY)
        if today > due:
            due += relativedelta(months=1)
        return due

    def _int_due_reminder_invoices(self):
        """Open invoices due by the coming 10th (including past-due ones), oldest first."""
        self.ensure_one()
        company = self.env.company
        return self.env["account.move"].sudo().search(
            company._int_open_invoice_domain() + [
                ("commercial_partner_id", "=", self.commercial_partner_id.id),
                ("invoice_date_due", "<=", self._int_due_reminder_date()),
            ],
            order="invoice_date_due, id",
        )

    def _int_late_fee_rate_label(self):
        return self.env.company._int_late_fee_rate_label()

    def _int_late_fee_notice(self, company):
        """For the invoice list's notice: this customer's unpaid late fees on ``company``, and
        the past-due invoices and fees to pay to order on account again. False when none."""
        self.ensure_one()
        commercial = self.commercial_partner_id
        Move = self.env["account.move"].sudo()
        base = company._int_open_invoice_domain() + [("commercial_partner_id", "=", commercial.id)]
        fees = Move.search(base + [("int_is_late_fee", "=", True)], order="invoice_date desc, id desc")
        if not fees:
            return False
        today = fields.Date.context_today(self)
        to_pay = Move.search(
            base + ["|", ("invoice_date_due", "<", today), ("int_is_late_fee", "=", True)],
            order="invoice_date_due, id",
        )
        currency = fees[0].currency_id
        same_currency = len(to_pay.currency_id) == 1
        return {
            "fees": fees,
            "fee_total": format_amount(self.env, sum(fees.mapped("amount_residual")), currency),
            "date": fees[0].invoice_date,
            "pay_ids": "-".join(str(move_id) for move_id in to_pay.ids) if same_currency else "",
        }

    def _int_followup_on_account(self):
        """True when the customer can order on account (payment terms other than Immediate)."""
        self.ensure_one()
        return self._int_on_terms(self.env.company)
