from odoo import api, fields, models
from odoo.tools import format_date

# Monthly statement (SPEC decision 81): on the 1st, every customer on account terms with an
# open balance gets one email listing all their open invoices, with Pay All and a link to each.
INT_STATEMENT_DAY = 1
# The daily check catches up for a few days if the server missed the 1st.
INT_STATEMENT_CATCH_UP_DAYS = 4


class ResCompany(models.Model):
    _inherit = "res.company"

    int_statement_active = fields.Boolean(
        string="Monthly Statements",
        help="On the 1st of each month, email every customer on account terms who has an open "
             "balance a statement of all their open invoices, with Pay All.",
    )
    int_statement_last_run = fields.Date(readonly=True, copy=False)

    def write(self, vals):
        # Turning it on starts with the next 1st; Send Statements Now sends one by hand.
        if vals.get("int_statement_active"):
            turning_on = self.filtered(lambda company: not company.int_statement_active)
        else:
            turning_on = self.browse()
        result = super().write(vals)
        if turning_on:
            turning_on.sudo().write({"int_statement_last_run": fields.Date.context_today(self)})
        return result

    @api.model
    def _int_cron_statements(self):
        """Daily: statements from the 1st, once a month."""
        today = fields.Date.context_today(self)
        if not INT_STATEMENT_DAY <= today.day < INT_STATEMENT_DAY + INT_STATEMENT_CATCH_UP_DAYS:
            return
        first = today.replace(day=INT_STATEMENT_DAY)
        for company in self.sudo().search([("int_statement_active", "=", True)]):
            if company.int_statement_last_run and company.int_statement_last_run >= first:
                continue
            company = company.with_company(company)
            company._int_send_statements(today)
            company.int_statement_last_run = today

    def _int_send_statements(self, today):
        """Email a statement to each customer on terms with an open balance. Returns the count."""
        self.ensure_one()
        company = self.sudo().with_company(self)
        groups = company.env["account.move"]._read_group(
            company._int_open_invoice_domain(), ["commercial_partner_id"],
        )
        customers = company.env["res.partner"].union(*(partner for (partner,) in groups)).filtered(
            lambda partner: partner._int_on_terms(company)
        )
        template = company.env.ref("int_account_customizations.mail_template_statement")
        sent = 0
        for customer in customers:
            recipient = customer.browse(customer.address_get(["invoice"])["invoice"])
            if not recipient.email:
                recipient = customer
            if not recipient.email:
                customer.message_post(
                    body=self.env._("No statement sent: this customer has no email address."),
                    subtype_xmlid="mail.mt_note",
                )
                continue
            template.with_company(company).send_mail(recipient.id)
            customer.message_post(
                body=self.env._("Statement for %(date)s emailed to %(email)s.",
                                date=format_date(self.env, today), email=recipient.email),
                subtype_xmlid="mail.mt_note",
            )
            sent += 1
        return sent


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    int_statement_active = fields.Boolean(related="company_id.int_statement_active", readonly=False)

    def action_int_send_statements_now(self):
        """Send this month's statement today, for this company (testing, or a missed month)."""
        self.ensure_one()
        sent = self.company_id._int_send_statements(fields.Date.context_today(self))
        return self._int_notify(self.env._("Statements sent: %(count)s.", count=sent))


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _int_statement_invoices(self):
        """All this customer's open invoices on the current company, oldest due date first."""
        self.ensure_one()
        return self.env["account.move"].sudo().search(
            self.env.company._int_open_invoice_domain() + [
                ("commercial_partner_id", "=", self.commercial_partner_id.id),
            ],
            order="invoice_date_due, id",
        )

    def _int_statement_past_due(self, invoices):
        today = fields.Date.context_today(self)
        return invoices.filtered(lambda move: move.invoice_date_due and move.invoice_date_due < today)

    def _int_statement_month(self):
        """'December 2026'."""
        return format_date(self.env, fields.Date.context_today(self), date_format="MMMM y")
