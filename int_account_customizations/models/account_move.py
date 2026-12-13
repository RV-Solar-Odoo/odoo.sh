from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import date_utils

# My Portal invoice statuses, in the order the invoice list shows them.
INT_PORTAL_STATUSES = [
    ("overdue", "Overdue"),
    ("due_now", "Due Now"),
    ("unpaid", "Unpaid"),
    ("credit", "Credit"),
    ("paid", "Paid"),
]
# Payment states that count as paid. In Payment is paid and waiting for the bank match.
INT_PAID_STATES = ("paid", "in_payment", "reversed", "invoicing_legacy")
INT_CUSTOMER_TYPES = ("out_invoice", "out_refund", "out_receipt")
INT_PAYABLE_TYPES = ("out_invoice", "out_receipt")


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model
    def _int_due_now_until(self, today):
        """Last due date that counts as Due Now: the end of the current month.

        On Net 10th terms an invoice is Due Now from the 1st of the month it is due
        (the 1st to the 10th) and Overdue from the 11th.
        """
        return date_utils.end_of(today, "month")

    def _int_portal_status(self, today=None):
        """Overdue, Due Now, Unpaid, Credit (an open credit note) or Paid.

        False for a draft or cancelled entry.
        """
        self.ensure_one()
        if self.state != "posted":
            return False
        if self.payment_state in INT_PAID_STATES or self.currency_id.is_zero(self.amount_residual):
            return "paid"
        if self.move_type == "out_refund":
            return "credit"
        today = today or fields.Date.context_today(self)
        due = self.invoice_date_due or self.invoice_date
        if not due:
            return "unpaid"
        if due < today:
            return "overdue"
        if due <= self._int_due_now_until(today):
            return "due_now"
        return "unpaid"

    @api.model
    def _int_portal_status_domain(self, status, today=None):
        """Domain for one portal status, matching ``_int_portal_status``."""
        today = today or fields.Date.context_today(self)
        posted = Domain("state", "=", "posted") & Domain("move_type", "in", INT_CUSTOMER_TYPES)
        paid = Domain("payment_state", "in", INT_PAID_STATES) | Domain("amount_residual", "=", 0)
        if status == "paid":
            return posted & paid
        open_ = posted & ~paid
        if status == "credit":
            return open_ & Domain("move_type", "=", "out_refund")
        open_ &= Domain("move_type", "in", INT_PAYABLE_TYPES)
        until = self._int_due_now_until(today)
        if status == "overdue":
            return open_ & Domain("invoice_date_due", "<", today)
        if status == "due_now":
            return open_ & Domain("invoice_date_due", ">=", today) & Domain("invoice_date_due", "<=", until)
        if status == "unpaid":
            return open_ & (Domain("invoice_date_due", ">", until) | Domain("invoice_date_due", "=", False))
        raise ValueError(status)

    def _has_to_be_paid(self):
        """No Pay Now on an invoice that's already paid. Odoo still offers it on In Payment
        (paid, waiting for the bank match) because the balance stays open until then."""
        return super()._has_to_be_paid() and self.payment_state not in INT_PAID_STATES

    def _int_portal_sort_key(self, today):
        """Overdue, Due Now, Unpaid, Credit, Paid; oldest due date first, newest first once paid."""
        self.ensure_one()
        ranks = {key: rank for rank, (key, _label) in enumerate(INT_PORTAL_STATUSES)}
        status = self._int_portal_status(today)
        due = self.invoice_date_due or self.invoice_date or fields.Date.today()
        if status == "paid":
            return (ranks["paid"], -due.toordinal(), -self.id)
        return (ranks.get(status, len(ranks)), due.toordinal(), self.id)

    def _int_can_batch_pay(self, today=None):
        """Can be ticked for Pay Selected: an open customer invoice with a balance."""
        self.ensure_one()
        return (
            self.move_type in INT_PAYABLE_TYPES
            and self._int_portal_status(today) in ("overdue", "due_now", "unpaid")
            and self.currency_id.compare_amounts(self.amount_residual, 0.0) > 0
        )
