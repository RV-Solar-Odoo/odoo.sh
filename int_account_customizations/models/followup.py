from odoo import fields, models
from odoo.tools import format_amount

from .account_move import INT_PAID_STATES, INT_PAYABLE_TYPES

# Payment reminder emails (SPEC decision 77). Staff pick these templates on Accounting →
# Follow-up Levels. Each email finds its own invoices, total and links here, so it doesn't
# depend on what Odoo's follow-up passes to the template.
INT_NET_10TH_XMLID = "int_account_customizations.payment_term_net_10th"


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _int_followup_invoices(self):
        """Open customer invoices due today or earlier, oldest due date first, for this
        customer on the current company."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        return self.env["account.move"].sudo().search([
            ("commercial_partner_id", "=", self.commercial_partner_id.id),
            ("company_id", "=", self.env.company.id),
            ("move_type", "in", INT_PAYABLE_TYPES),
            ("state", "=", "posted"),
            ("payment_state", "not in", INT_PAID_STATES),
            ("amount_residual", ">", 0),
            ("invoice_date_due", "<=", today),
        ], order="invoice_date_due, id")

    def _int_followup_total(self, invoices):
        """The balance of ``invoices``, formatted in their currency (one amount per currency)."""
        parts = []
        for currency in invoices.currency_id:
            amount = sum(invoices.filtered(lambda move, c=currency: move.currency_id == c).mapped("amount_residual"))
            parts.append(format_amount(self.env, amount, currency))
        return " + ".join(parts)

    def _int_followup_greeting(self):
        """The name to greet: the company, or the person and their company."""
        self.ensure_one()
        if self.parent_id and not self.is_company:
            return f"{self.name} ({self.parent_id.name})"
        return self.name or ""

    def _int_followup_on_net_10th(self):
        """True when the customer's sales payment terms are our Net 10th (by XML ID)."""
        self.ensure_one()
        term = self.env.ref(INT_NET_10TH_XMLID, raise_if_not_found=False)
        commercial = self.commercial_partner_id.sudo().with_company(self.env.company)
        return bool(term) and commercial.property_payment_term_id == term

    def _int_followup_base_url(self):
        website = self.env["website"].sudo().search([("company_id", "=", self.env.company.id)], limit=1) \
            if "website" in self.env else False
        return (website and website.domain and website.get_base_url()) or self.get_base_url()

    def _int_followup_pay_url(self, invoices):
        """Pay Selected with these invoices ticked (asks them to sign in first)."""
        return f"{self._int_followup_base_url()}/my/invoices/pay?invoice_ids={'-'.join(str(i) for i in invoices.ids)}"

    def _int_followup_account_url(self):
        return f"{self._int_followup_base_url()}/my/invoices"

    def _int_followup_invoice_url(self, invoice):
        """The invoice's own page, which opens without signing in and has Odoo's Pay Now."""
        return self._int_followup_base_url() + invoice.sudo().get_portal_url()
