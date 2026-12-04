import logging

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError

from .sale_order import CANCEL_REASONS

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    int_on_account = fields.Boolean(
        string="Placed on Account",
        copy=False,
        readonly=True,
        help="Placed at checkout on the dealer's payment terms, without a card payment.",
    )
    int_cancel_scope = fields.Selection(
        [
            ("order", "Whole order"),
            ("backorder", "Backordered items"),
        ],
        string="Cancellation covers",
        default="order",
        copy=False,
    )

    def _get_no_effect_on_threshold_lines(self):
        """Coupons and promotions only count, and only discount, what is paid for now.

        Open backorder lines are left out of coupon minimums and discounts. A dealer's
        own discount is in the pricelist price, so it still applies to them.
        """
        lines = super()._get_no_effect_on_threshold_lines()
        return lines | self.order_line.filtered(lambda line: line._int_is_open_backorder())

    # What checkout charges

    def _int_amount_due_now(self):
        """What the customer pays at checkout: nothing on account, otherwise the order
        less its backordered lines."""
        self.ensure_one()
        if self.int_on_account:
            return 0.0
        return self._int_pay_now_amount()

    def _int_checkout_summary(self):
        """Figures for the payment-step summary of a split cart: today, and later.

        Today is the lines that ship now, with their shipping and tax, and adds up to the
        pay-now amount. Later is the open backorder lines with their tax; their shipping is
        quoted when they ship. Each tax is the group total less its untaxed lines, so the
        rows always add up and are 0 for a tax-exempt customer.
        """
        self.ensure_one()
        currency = self.currency_id
        later_lines = self._int_backorder_lines()
        now_lines = self.order_line - later_lines - self.order_line.filtered("display_type")
        shipping_lines = now_lines.filtered("is_delivery")
        now_items = currency.round(sum((now_lines - shipping_lines).mapped("price_subtotal")))
        now_shipping = currency.round(sum(shipping_lines.mapped("price_subtotal")))
        due_today = self._int_pay_now_amount()
        later_items = currency.round(sum(later_lines.mapped("price_subtotal")))
        later_total = self._int_backorder_amount()
        later_qty = sum(later_lines.mapped("product_uom_qty"))
        return {
            "now_items": now_items,
            "now_shipping": now_shipping,
            "now_tax": currency.round(due_today - now_items - now_shipping),
            "due_today": due_today,
            "later_qty": int(later_qty) if float(later_qty).is_integer() else later_qty,
            "later_items": later_items,
            "later_tax": currency.round(later_total - later_items),
            "later_total": later_total,
        }

    def _int_payment_matches(self, tx):
        """Whether ``tx`` paid what checkout asked for.

        That is the order total, less the open backorder lines when there are any.
        The thank-you page uses this instead of comparing with the full total.
        """
        self.ensure_one()
        expected = self._int_pay_now_amount() if self._int_backorder_lines() else self.amount_total
        return not self.currency_id.compare_amounts(tx.amount, expected)

    def _int_terms_for(self, user):
        """Whether ``user`` can place this cart on their company's payment terms.

        Same dict as ``res.partner._int_terms_status``. Only a logged-in portal user
        ordering for their own company can use it.
        """
        self.ensure_one()
        empty = {"on_terms": False, "eligible": False, "reason": False, "term": False, "available": 0.0}
        if user._is_public():
            return empty
        if not user.share:
            self._int_log_terms(user, "internal user, not a portal login")
            return empty
        commercial = user.partner_id.commercial_partner_id
        if self.partner_id.commercial_partner_id != commercial:
            self._int_log_terms(user, "cart belongs to another customer")
            return empty
        if user.int_portal_ordering_blocked():
            self._int_log_terms(user, "this login's role can't place orders")
            return empty
        status = commercial._int_terms_status(
            self.company_id,
            self._int_pay_now_amount(),
            show_figures=user.int_portal_can("view_credit"),
        )
        if not status["eligible"]:
            self._int_log_terms(user, status["reason"] or "no payment terms for this company")
        return status

    def _int_log_terms(self, user, why):
        """Server log line saying why checkout didn't offer Pay on Account.

        The page hides the option for customers not on terms, so this is how staff
        find out which record and company it read.
        """
        commercial = user.partner_id.commercial_partner_id
        per_company = "; ".join(
            "%s: terms=%s limit=%s credit limits %s" % (
                company.name,
                commercial.sudo().with_company(company).property_payment_term_id.display_name or "none",
                commercial.sudo().with_company(company).credit_limit,
                "on" if company.sudo().account_use_credit_limit else "off",
            )
            for company in self.env["res.company"].sudo().search([])
        )
        _logger.info(
            "No Pay on Account for %s on %s: %s. Login %s (id %s) -> contact %s (id %s) -> "
            "terms read from %s (id %s). Cart company %s. Cart customer %s (id %s). %s",
            user.login, self.name, why, user.login, user.id,
            user.partner_id.display_name, user.partner_id.id,
            commercial.display_name, commercial.id, self.company_id.name,
            self.partner_id.display_name, self.partner_id.id, per_company,
        )

    def _int_place_without_payment(self, mode, user):
        """Confirm the cart with no card payment.

        ``account``: on the dealer's payment terms, when they are eligible for this amount.
        ``backorder``: everything in the cart is backordered, so there is nothing to pay yet.
        """
        self.ensure_one()
        if self.state not in ("draft", "sent"):
            raise UserError(_("This order has already been placed."))
        if user.int_portal_ordering_blocked():
            raise UserError(_("Ask your account owner to order."))
        self._check_cart_is_ready_to_be_paid()
        if mode == "account":
            status = self._int_terms_for(user)
            if not status["eligible"]:
                raise UserError(status["reason"] or _("This order can't be placed on account. Pay by card."))
            values = {"int_on_account": True}
            if status["term"]:
                values["payment_term_id"] = status["term"].id
            self.write(values)
            body = _(
                "Placed on account at checkout by %(user)s (%(term)s). Nothing was charged. "
                "What ships now is invoiced and emailed automatically; backordered items are "
                "invoiced when their delivery is validated.",
                user=user.name,
                term=status["term"].display_name if status["term"] else _("payment terms"),
            )
        elif mode == "backorder":
            if not self._int_backorder_lines() or self.currency_id.compare_amounts(self._int_pay_now_amount(), 0.0) > 0:
                raise UserError(_("This order needs a payment."))
            body = _("Placed at checkout by %(user)s with everything on backorder. Nothing was charged.", user=user.name)
        else:
            raise UserError(_("Choose how to place the order."))
        self._validate_order()
        self.message_post(body=body, subtype_xmlid="mail.mt_note")
        if mode == "account":
            self.sudo()._int_invoice_on_account()
        return True

    # Invoicing orders placed on account

    def _int_invoice_on_account(self):
        """Invoice what can be billed now on orders placed on account, post it and email it.

        Like a card order's invoice, but sent: the dealer pays it later, on their terms.
        Open backorder lines are left off (``_force_lines_to_invoice_policy_order`` keeps
        them at 0) and invoiced when their delivery is validated. A failure never blocks
        the order or the delivery: it is logged on the order for staff to invoice by hand.
        """
        invoices = self.env["account.move"]
        for order in self.filtered(lambda so: so.int_on_account and so.state == "sale"):
            order = order.with_company(order.company_id)
            try:
                with self.env.cr.savepoint():
                    order._force_lines_to_invoice_policy_order()
                    to_invoice = order.order_line.filtered(
                        lambda line: not line.display_type
                        and line.qty_to_invoice > 0
                        and not line.product_id.uom_id.is_zero(line.qty_to_invoice)
                    )
                    if not to_invoice:
                        continue
                    new = order.with_context(raise_if_nothing_to_invoice=False)._create_invoices(final=True)
                    new.filtered(lambda move: move.state == "draft").action_post()
                    for invoice in new:
                        invoice._portal_ensure_token()
            except Exception as error:  # noqa: BLE001 - reported on the order, never blocks it
                _logger.exception("On-account invoice failed for %s", order.name)
                order.message_post(body=_(
                    "The invoice for this on-account order could not be created automatically (%(error)s). "
                    "Create and send it by hand.",
                    error=str(error),
                ), subtype_xmlid="mail.mt_note")
                continue
            if new:
                order.message_post(body=_(
                    "Invoiced on account: %(invoices)s. Emailed to the customer.",
                    invoices=Markup(", ").join(invoice._get_html_link() for invoice in new),
                ), subtype_xmlid="mail.mt_note")
                invoices |= new
        if invoices:
            self._int_send_on_account_invoices(invoices)
        return invoices

    def _int_send_on_account_invoices(self, invoices):
        """Email the invoices once the transaction commits, as Odoo's automatic invoicing does."""
        invoices = invoices.filtered(lambda move: move.state == "posted" and not move.is_move_sent)
        if not invoices:
            return
        options = {"allow_raising": False, "allow_fallback_pdf": True}
        template_id = self.env["ir.config_parameter"].sudo().get_param("sale.default_invoice_email_template")
        template = self.env["mail.template"].sudo().browse(int(template_id)).exists() if template_id and template_id.isdigit() else False
        if template:
            options["mail_template"] = template
        for company, company_invoices in invoices.grouped("company_id").items():
            self.env["account.move.send"].sudo().with_company(company)._generate_and_send_invoices_post_commit(
                company_invoices, **options,
            )

    def action_int_release_backorder(self):
        """A released backorder that has already shipped is invoiced now, for on-account orders."""
        result = super().action_int_release_backorder()
        for order in self.filtered("int_on_account"):
            moves = order.order_line.filtered("int_backorder").move_ids.filtered(lambda move: move.state != "cancel")
            if moves and all(move.state == "done" for move in moves):
                order.sudo()._int_invoice_on_account()
            else:
                order.message_post(body=_(
                    "This order is on account: the backorder is invoiced and emailed automatically when "
                    "its delivery is validated. Add any backorder shipping before then."
                ), subtype_xmlid="mail.mt_note")
        return result

    # Cancelling backordered items

    def _int_cancellable_backorder_lines(self):
        """Backordered lines that have not shipped."""
        self.ensure_one()
        lines = self.order_line.filtered(lambda line: line.int_backorder and line.product_uom_qty)
        if not lines:
            return lines
        shipped = self.env["stock.move"].sudo().search([
            ("sale_line_id", "in", lines.ids),
            ("state", "=", "done"),
            ("location_dest_id.usage", "=", "customer"),
        ]).sale_line_id
        return lines - shipped

    def _int_can_cancel_backorder(self, user):
        self.ensure_one()
        return (
            self.state == "sale"
            and user.int_portal_can("cancel_orders")
            and self._int_owned_by(user)
            and self.int_cancel_state != "requested"
            and bool(self._int_cancellable_backorder_lines())
        )

    def int_portal_cancel_backorder(self, user, reason, note):
        """Customer cancels the backordered items. Returns "cancelled" or "requested".

        Cancelled straight away while the backorder is only on a draft purchase order.
        Once the purchase is confirmed with the vendor, or the items have been released
        for invoicing, it becomes a request for staff.
        """
        self.ensure_one()
        if not user.int_portal_can("cancel_orders") or not self._int_owned_by(user):
            raise UserError(_("You cannot cancel items on this order."))
        if self.state != "sale":
            raise UserError(_("Only a confirmed order can be changed."))
        if self.int_cancel_state == "requested":
            raise UserError(_("A cancellation request is already open."))
        if reason not in dict(CANCEL_REASONS):
            raise UserError(_("Choose a reason."))
        lines = self._int_cancellable_backorder_lines()
        if not lines:
            raise UserError(_("There are no backordered items left to cancel."))
        order = self.sudo()
        confirmed = self.env["purchase.order"].sudo()._int_backorder_confirmed_lines(lines)
        if not confirmed and not lines.filtered("int_backorder_released"):
            order._int_backorder_cancel(lines, user)
            order.message_post(body=_(
                "Reason: %(reason)s. %(note)s",
                reason=dict(CANCEL_REASONS).get(reason, ""),
                note=note or "",
            ), subtype_xmlid="mail.mt_note")
            return "cancelled"
        order.write({
            "int_cancel_state": "requested",
            "int_cancel_scope": "backorder",
            "int_cancel_reason": reason,
            "int_cancel_note": note or False,
            "int_cancel_refund_pref": False,
            "int_cancel_requested_by": user.id,
            "int_cancel_requested_on": fields.Datetime.now(),
            "int_cancel_decided_by": False,
            "int_cancel_decision_note": False,
        })
        order.message_post(body=_(
            "Cancellation of the backordered items requested. The purchase is already confirmed "
            "with the vendor, or the items were released for invoicing. Nothing has been cancelled yet."
        ))
        order._int_alert_cancel_request()
        return "requested"

    def int_portal_request_cancel(self, user, reason, note, preference):
        self.ensure_one()
        result = super().int_portal_request_cancel(user, reason, note, preference)
        self.sudo().int_cancel_scope = "order"
        return result

    def int_confirm_cancellation(self, staff, preference, note):
        """Staff approval. A backorder request cancels only the backordered items."""
        self.ensure_one()
        if self.int_cancel_scope != "backorder":
            return super().int_confirm_cancellation(staff, preference, note)
        if not staff.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only a sales manager can confirm a cancellation."))
        if self.int_cancel_state != "requested":
            raise UserError(_("There is no open cancellation request."))
        lines = self._int_cancellable_backorder_lines()
        if not lines:
            raise UserError(_("The backordered items have shipped since the request. Nothing was cancelled."))
        invoiced = lines.filtered(lambda line: line.qty_invoiced)
        self._int_backorder_cancel(lines, staff)
        self.write({
            "int_cancel_state": "approved",
            "int_cancel_decided_by": staff.id,
            "int_cancel_decision_note": note or False,
        })
        body = _("Cancellation of the backordered items confirmed.")
        if invoiced:
            body = _(
                "%(body)s They were already invoiced: issue a credit note for %(items)s.",
                body=body,
                items=", ".join(invoiced.product_id.mapped("display_name")),
            )
        self.message_post(body=body)
        return True


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _int_shipping_quote_qty(self):
        """Backordered units ship later and are charged shipping then."""
        qty = super()._int_shipping_quote_qty()
        backorder = self._int_backorder_qty()
        if not backorder:
            return qty
        backorder = self.product_id.uom_id._compute_quantity(backorder, self.product_uom_id)
        return max(qty - backorder, 0.0)
