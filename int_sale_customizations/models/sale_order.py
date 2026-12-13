import csv
import io
import logging
import os
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare

from .po_claude import (
    PoReadError,
    file_blocks,
    read_purchase_order,
    text_blocks,
)
from .po_parse import (
    PoParseError,
    join_positioned_text,
    match_pdf_text,
    match_sheet_rows,
    parse_csv_bytes,
    parse_quantity,
    parse_sheet_rows,
)

_logger = logging.getLogger(__name__)


CANCEL_REASONS = [
    ("no_longer_needed", "No longer needed"),
    ("ordered_wrong_item", "Ordered the wrong item"),
    ("found_elsewhere", "Found it elsewhere"),
    ("delay", "Delay"),
    ("other", "Other"),
]


# Checkout Memo (SPEC decision 71).
INT_MEMO_MAX = 1000

class SaleOrder(models.Model):
    _inherit = "sale.order"

    int_cancel_state = fields.Selection(
        [
            ("none", "None"),
            ("requested", "Requested"),
            ("approved", "Approved"),
            ("denied", "Denied"),
        ],
        string="Cancellation",
        default="none",
        tracking=True,
        copy=False,
    )
    int_cancel_reason = fields.Selection(CANCEL_REASONS, string="Cancel reason", copy=False)
    int_cancel_note = fields.Text(string="Cancel note", copy=False)
    int_cancel_refund_pref = fields.Selection(
        [
            ("store_credit", "Store credit"),
            ("original", "Original payment method"),
        ],
        string="Refund preference",
        copy=False,
    )
    int_cancel_requested_by = fields.Many2one("res.users", copy=False)
    int_cancel_requested_on = fields.Datetime(copy=False)
    int_cancel_decided_by = fields.Many2one("res.users", copy=False)
    int_cancel_decision_note = fields.Text(copy=False)
    int_cancel_settled = fields.Boolean(copy=False)
    int_uploaded_po = fields.Boolean(
        string="Uploaded PO",
        copy=False,
        help="The dealer added this order from Upload a PO. The PO # column shows its customer reference.",
    )
    int_po_attachment_id = fields.Many2one(
        "ir.attachment",
        string="Uploaded PO file",
        copy=False,
        ondelete="set null",
    )
    int_memo = fields.Text(
        string="Memo",
        copy=False,
        help="The dealer's free-form note from checkout (a PO number, job name, anything). "
             "Shown in My Orders. Not printed on the order.",
    )
    int_ship_location_type = fields.Selection(related="partner_shipping_id.int_location_type")
    int_ship_has_dock = fields.Boolean(related="partner_shipping_id.int_has_loading_dock")
    int_ship_has_forklift = fields.Boolean(related="partner_shipping_id.int_has_forklift")

    def _int_portal_shipments(self):
        """Tracking for each order, read from the pickings already on those orders.

        One pass over the outgoing shipments. Cancelled shipments are left out.
        ``partial`` is true when something has shipped and something is still open.
        """
        pickings = self.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "outgoing" and picking.state != "cancel"
        )
        pickings.mapped("carrier_tracking_ref")
        pickings.mapped("carrier_tracking_url")
        pickings.mapped("carrier_id")
        grouped = {}
        for picking in pickings.sorted("id"):
            grouped.setdefault(picking.sale_id.id, []).append(picking)
        result = {}
        for order in self:
            rows = []
            links = []
            shipped = False
            still_open = False
            for picking in grouped.get(order.id, []):
                picking_links = picking._int_portal_tracking_links()
                done = picking.state == "done"
                if done:
                    shipped = True
                    links.extend(picking_links)
                else:
                    still_open = True
                rows.append({
                    "name": picking.name,
                    "done": done,
                    "links": picking_links,
                })
            result[order.id] = {
                "links": links,
                "partial": shipped and still_open,
                "shipments": rows,
            }
        return result

    @api.model
    def _int_clean_memo(self, text):
        """Checkout memo as stored: trimmed, Windows line ends folded, at most INT_MEMO_MAX characters."""
        text = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        return text[: INT_MEMO_MAX].strip()

    def _int_set_checkout_memo(self, text):
        """Save the checkout memo on a cart. A placed order keeps the memo it was placed with."""
        self.ensure_one()
        if self.state not in ("draft", "sent"):
            raise UserError(_("This order has already been placed."))
        memo = self._int_clean_memo(text)
        if (self.int_memo or "") != memo:
            self.int_memo = memo or False
        return memo

    def _int_owned_by(self, user):
        self.ensure_one()
        return self.partner_id.commercial_partner_id == user.partner_id.commercial_partner_id

    def action_confirm(self):
        result = super().action_confirm()
        for order in self.filtered("int_uploaded_po"):
            order._int_po_keep_file()
        return result

    def _int_po_attachment(self):
        """The dealer's uploaded file, including one saved before this link existed."""
        self.ensure_one()
        if self.int_po_attachment_id:
            return self.int_po_attachment_id.sudo()
        if not self.int_uploaded_po:
            return self.env["ir.attachment"]
        return self.env["ir.attachment"].sudo().search([
            ("res_model", "=", "sale.order"),
            ("res_id", "=", self.id),
            ("res_field", "=", False),
        ], order="id desc", limit=1)

    def _int_po_portal_file(self):
        """Filename for the order page, or an empty string."""
        self.ensure_one()
        return self._int_po_attachment().name or ""

    def _int_po_keep_file(self, attachment=None):
        """Keep the uploaded file on this order and on its chatter.

        Checkout confirms this same order, so the file placed here is the one
        on the quotation. A portal post can drop the chatter link; put it back.
        """
        self.ensure_one()
        attachment = (attachment or self._int_po_attachment()).sudo()
        if not attachment:
            return attachment
        if attachment.res_model != "sale.order" or attachment.res_id != self.id or attachment.public:
            attachment.write({
                "res_model": "sale.order",
                "res_id": self.id,
                "public": False,
            })
        if self.int_po_attachment_id != attachment:
            self.sudo().write({"int_po_attachment_id": attachment.id, "int_uploaded_po": True})
        Message = self.env["mail.message"].sudo()
        linked = Message.search([
            ("model", "=", "sale.order"),
            ("res_id", "=", self.id),
            ("attachment_ids", "in", attachment.ids),
        ], limit=1)
        if linked:
            return attachment
        existing = Message.search([
            ("model", "=", "sale.order"),
            ("res_id", "=", self.id),
            ("body", "ilike", "Purchase order uploaded from My Portal"),
        ], limit=1)
        if existing:
            existing.write({"attachment_ids": [(4, attachment.id)]})
            return attachment
        message = self.sudo().with_context(mail_create_nosubscribe=True).message_post(
            body=_("Purchase order uploaded from My Portal."),
            subtype_xmlid="mail.mt_note",
            attachment_ids=[attachment.id],
        )
        if attachment not in message.attachment_ids:
            message.sudo().write({"attachment_ids": [(4, attachment.id)]})
        return attachment

    def _int_outgoing(self):
        self.ensure_one()
        return self.picking_ids.filtered(lambda picking: picking.picking_type_code == "outgoing")

    def _int_cancel_blocked_reason(self):
        """Why this order cannot be cancelled, or False when it can."""
        self.ensure_one()
        if self.state not in ("sale", "sent"):
            return _("Only a confirmed order can be cancelled.")
        outgoing = self._int_outgoing()
        if outgoing.filtered(lambda picking: picking.state == "done"):
            return _("A delivery has already shipped.")
        labeled = outgoing.filtered(
            lambda picking: picking.state not in ("cancel", "done") and picking.carrier_tracking_ref
        )
        if labeled:
            return _("A shipping label has already been created.")
        if self.int_cancel_state not in ("none", "denied"):
            return _("A cancellation request is already open.")
        return False

    def _int_cancel_needs_refund(self):
        self.ensure_one()
        invoices = self.invoice_ids.filtered(
            lambda move: move.state == "posted" and move.move_type == "out_invoice"
        )
        return any(float_compare(invoice.amount_total, invoice.amount_residual, precision_rounding=invoice.currency_id.rounding) > 0 for invoice in invoices)

    @api.model
    def _int_portal_backordered_ids(self, commercial):
        """Ids of this dealer's orders with a backorder still open."""
        moves = self.env["stock.picking"]._int_portal_backorder_moves(commercial)
        return (moves.sale_line_id.order_id | moves.picking_id.sale_id).ids

    @api.model
    def _int_portal_order_domain(self, commercial, search=None, search_in="all", filterby="all", date_begin=None, date_end=None, backorders=True):
        """Orders for one dealer, plus the portal search and status filters.

        ``backorders`` is the My Orders "Show backorders" box. Unticked, orders
        with an open backorder are left out.
        """
        domain = [("partner_id", "child_of", commercial.id)]
        if not backorders:
            domain.append(("id", "not in", self._int_portal_backordered_ids(commercial)))
        if filterby == "cancelled":
            domain.append(("state", "=", "cancel"))
        elif filterby == "cancel_requested":
            domain += [("state", "=", "sale"), ("int_cancel_state", "=", "requested")]
        elif filterby == "shipped":
            domain += [("state", "=", "sale"), ("delivery_status", "=", "full")]
        elif filterby == "open":
            domain += [("state", "=", "sale"), ("delivery_status", "in", (False, "pending", "started", "partial"))]
        elif filterby == "backordered":
            domain += [("state", "=", "sale"), ("id", "in", self._int_portal_backordered_ids(commercial))]
        else:
            domain.append(("state", "in", ("sale", "cancel")))
        if date_begin:
            domain.append(("date_order", ">=", fields.Datetime.to_datetime(date_begin)))
        if date_end:
            end = fields.Datetime.to_datetime(date_end) + timedelta(days=1)
            domain.append(("date_order", "<", end))
        term = (search or "").strip()
        if not term:
            return domain
        search_in = search_in or "all"
        pieces = []
        if search_in in ("all", "name"):
            pieces.append([("name", "ilike", term)])
        if search_in in ("all", "po"):
            pieces.append([("client_order_ref", "ilike", term)])
        if search_in in ("all", "memo"):
            pieces.append([("int_memo", "ilike", term)])
        if search_in in ("all", "ship"):
            pieces.append(["|", "|", "|",
                ("partner_shipping_id.name", "ilike", term),
                ("partner_shipping_id.street", "ilike", term),
                ("partner_shipping_id.city", "ilike", term),
                ("partner_shipping_id.zip", "ilike", term),
            ])
        if search_in in ("all", "product"):
            pieces.append(["|",
                ("order_line.product_id.default_code", "ilike", term),
                ("order_line.product_id.name", "ilike", term),
            ])
        if search_in in ("all", "serial"):
            pieces.append([("id", "in", self._int_serial_order_ids(commercial, term))])
        if not pieces:
            return domain + [("id", "=", 0)]
        if len(pieces) == 1:
            return domain + pieces[0]
        combined = []
        for extra in pieces:
            combined = (["|"] + combined + extra) if combined else extra
        return domain + combined

    @api.model
    def _int_serial_order_ids(self, commercial, term):
        if not self._int_portal_commercial_allowed(commercial):
            return []
        lots = self.env["stock.lot"].sudo().search([("name", "ilike", term)])
        if not lots:
            return []
        pickings = self.env["stock.picking"].sudo().search([
            ("move_line_ids.lot_id", "in", lots.ids),
            ("sale_id.partner_id", "child_of", commercial.id),
            ("picking_type_code", "=", "outgoing"),
        ])
        return pickings.sale_id.ids

    def _int_portal_commercial_allowed(self, commercial):
        user = self.env.user
        if user._is_public():
            return False
        if user.share and commercial != user.partner_id.commercial_partner_id:
            return False
        return True

    @api.model
    def _int_product_on_website(self, product, website):
        template = product.product_tmpl_id
        if not product.active or not product.sale_ok:
            return False
        company = website.company_id if website else self.env.company
        if product.company_id and company and product.company_id != company:
            return False
        if "is_published" in template._fields and not template.is_published:
            return False
        return True

    def _int_reorder_plan(self, website):
        """Lines that can go back in the cart, and the ones to explain first."""
        self.ensure_one()
        addable = self.env["sale.order.line"]
        skipped = []
        for line in self.order_line:
            product = line.product_id
            if line.display_type or not product or line._int_is_charge_line():
                continue
            if self._int_product_on_website(product, website):
                addable |= line
            elif not product.active or not product.sale_ok:
                skipped.append((product.display_name, _("Not available")))
            elif "is_published" in product.product_tmpl_id._fields and not product.product_tmpl_id.is_published:
                skipped.append((product.display_name, _("Not published on the website")))
            else:
                skipped.append((product.display_name, _("Not available")))
        return addable, skipped

    def _int_export_rows(self):
        """One list per product line, in the portal export column order.

        Only physical products are rows. Shipping, discount and coupon lines,
        down payments, sections and notes are left out; the delivery method is
        a column instead.
        """
        rows = []
        for order in self:
            shipments = order._int_portal_shipments().get(order.id, {})
            tracking = ", ".join(link["number"] for link in shipments.get("links") or [])
            ship = order.partner_shipping_id
            address = ", ".join(part for part in (
                ship.street, ship.street2, ship.city, ship.state_id.code, ship.zip, ship.country_id.code,
            ) if part)
            delivery_method = order.carrier_id.name or ", ".join(
                order.order_line.filtered(lambda item: item._is_delivery()).mapped("name")
            )
            for line in order.order_line.filtered(lambda item: item._int_is_product_line()):
                serials = line.move_ids.move_line_ids.filtered(
                    lambda move_line: move_line.state == "done" and move_line.lot_id
                ).lot_id.mapped("name")
                rows.append([
                    order.name,
                    fields.Datetime.to_string(order.date_order),
                    order.client_order_ref or "",
                    order.state,
                    ship.name or "",
                    address,
                    delivery_method,
                    line.product_id.default_code or "",
                    line.product_id.name or "",
                    line.product_uom_qty,
                    line.qty_delivered,
                    line.price_unit,
                    line.price_subtotal,
                    order.amount_total,
                    tracking,
                    ", ".join(serials),
                    ship.int_address_category or "",
                    ship.int_location_type or "",
                    "Yes" if ship.int_has_loading_dock else "No",
                    "Yes" if ship.int_has_forklift else "No",
                    order.int_memo or "",
                ])
        return rows

    @api.model
    def _int_export_header(self):
        return [
            "Order #", "Order date", "PO #", "Status", "Ship-to name", "Ship-to address", "Delivery method",
            "SKU", "Product", "Qty ordered", "Qty delivered", "Unit price", "Line subtotal",
            "Order total", "Tracking #s", "Serial #s",
            "Category", "Commercial/Residential", "Dock", "Forklift", "Memo",
        ]

    def int_portal_request_cancel(self, user, reason, note, preference):
        """Record a cancellation request. Does not cancel or refund the order."""
        self.ensure_one()
        if not user.int_portal_can("cancel_orders") or not self._int_owned_by(user):
            raise UserError(_("You cannot request cancellation on this order."))
        blocked = self._int_cancel_blocked_reason()
        if blocked:
            raise UserError(blocked)
        if reason not in dict(CANCEL_REASONS):
            raise UserError(_("Choose a reason."))
        needs_refund = self._int_cancel_needs_refund()
        if needs_refund and preference not in ("store_credit", "original"):
            raise UserError(_("Choose how the refund should be paid."))
        order = self.sudo()
        order.write({
            "int_cancel_state": "requested",
            "int_cancel_reason": reason,
            "int_cancel_note": note or False,
            "int_cancel_refund_pref": preference if needs_refund else False,
            "int_cancel_requested_by": user.id,
            "int_cancel_requested_on": fields.Datetime.now(),
            "int_cancel_decided_by": False,
            "int_cancel_decision_note": False,
        })
        order.message_post(body=_(
            "Cancellation requested. Nothing has been cancelled and nothing has been refunded."
        ))
        order._int_alert_cancel_request()

    def _int_alert_cancel_request(self):
        self.ensure_one()
        company = self.company_id
        users = company.int_cancel_notify_user_ids.filtered(lambda user: user.active and not user.share)
        if self.user_id and not self.user_id.share:
            users |= self.user_id
        commercial = self.partner_id.commercial_partner_id
        if self.int_cancel_scope == "backorder":
            subject = _("Cancel backordered items: %(order)s – %(dealer)s", order=self.name, dealer=commercial.name)
        else:
            subject = _("Cancel request: %(order)s – %(dealer)s", order=self.name, dealer=commercial.name)
        body = _(
            "Order %(order)s is %(state)s. Deliveries: %(pickings)s. Payment: %(payment)s. "
            "Reason: %(reason)s.",
            order=self.name,
            state=self.state,
            pickings=", ".join(
                f"{picking.name} ({picking.state})" for picking in self._int_outgoing()
            ) or _("none"),
            payment=self.invoice_status or "",
            reason=dict(CANCEL_REASONS).get(self.int_cancel_reason, ""),
        )
        self.message_post(subject=subject, body=body, partner_ids=users.partner_id.ids)
        for user in users:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=subject,
                note=body,
                user_id=user.id,
            )

    def int_confirm_cancellation(self, staff, preference, note):
        """Staff approval. Re-checks shipping, then cancels and settles money once."""
        self.ensure_one()
        if not staff.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only a sales manager can confirm a cancellation."))
        self.env.cr.execute("SELECT int_cancel_state, int_cancel_settled FROM sale_order WHERE id = %s FOR UPDATE", [self.id])
        state, settled = self.env.cr.fetchone()
        if state == "approved" or settled:
            raise UserError(_("This cancellation was already confirmed."))
        if state != "requested":
            raise UserError(_("There is no open cancellation request."))
        self.invalidate_recordset(["int_cancel_state", "int_cancel_settled"])
        outgoing_done = self._int_outgoing().filtered(lambda picking: picking.state == "done")
        if outgoing_done:
            raise UserError(_("A delivery has shipped since the request. The cancellation was not confirmed."))
        chosen = preference or self.int_cancel_refund_pref or "store_credit"
        if chosen not in ("store_credit", "original"):
            chosen = "store_credit"
        paid, invoices = self._int_paid_invoices()
        notes = self.env["account.move"]
        if invoices and paid <= 0:
            notes = self._int_reverse_invoices(invoices)
        elif paid > 0 and chosen == "store_credit":
            self._int_require_store_credit()
            notes = self._int_reverse_invoices(invoices)
            self._int_issue_store_credit(paid, notes)
        elif paid > 0:
            notes = self._int_reverse_invoices(invoices)
            self._int_refund_original(paid, invoices)
        if self.state != "cancel":
            self._action_cancel()
        self.write({
            "int_cancel_state": "approved",
            "int_cancel_settled": True,
            "int_cancel_decided_by": staff.id,
            "int_cancel_decision_note": note or False,
            "int_cancel_refund_pref": chosen if paid > 0 else self.int_cancel_refund_pref,
        })
        self.message_post(body=_(
            "Cancellation confirmed. Refund method: %(method)s. Amount: %(amount)s.",
            method=chosen if paid > 0 else _("no refund, the order was not paid"),
            amount=paid,
        ))

    def action_int_open_cancel_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancellation"),
            "res_model": "int.sale.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_order_id": self.id,
                "default_preference": self.int_cancel_refund_pref or "store_credit",
            },
        }

    def int_deny_cancellation(self, staff, note):
        self.ensure_one()
        if not staff.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only a sales manager can deny a cancellation."))
        if self.int_cancel_state != "requested":
            raise UserError(_("There is no open cancellation request."))
        if not (note or "").strip():
            raise UserError(_("A note is required to deny the request."))
        self.write({
            "int_cancel_state": "denied",
            "int_cancel_decided_by": staff.id,
            "int_cancel_decision_note": note.strip(),
        })
        self.message_post(body=_("Cancellation denied. %(note)s", note=note.strip()))
        self.activity_ids.filtered(lambda activity: activity.user_id == staff).action_feedback(feedback=note.strip())

    def _int_paid_invoices(self):
        self.ensure_one()
        invoices = self.invoice_ids.filtered(
            lambda move: move.state == "posted" and move.move_type == "out_invoice"
        )
        paid = 0.0
        for invoice in invoices:
            paid += invoice.amount_total - invoice.amount_residual
        return paid, invoices

    def _int_require_store_credit(self):
        company = self.company_id
        if not company.int_store_credit_program_id or not company.int_store_credit_product_id:
            raise UserError(_("Set the store credit program and top-up product on the company before confirming this refund."))

    def _int_reverse_invoices(self, invoices):
        reversal = self.env["account.move.reversal"].with_context(
            active_model="account.move",
            active_ids=invoices.ids,
        ).create({
            "reason": _("Cancellation %s", self.name),
        })
        reversal.reverse_moves()
        notes = reversal.new_move_ids
        drafts = notes.filtered(lambda move: move.state == "draft")
        if drafts:
            drafts.action_post()
        lines = (invoices | notes).line_ids.filtered(
            lambda line: line.account_id.account_type == "asset_receivable" and not line.reconciled
        )
        if lines.filtered("debit") and lines.filtered("credit"):
            lines.reconcile()
        return notes

    def _int_issue_store_credit(self, amount, notes):
        company = self.company_id
        product = company.int_store_credit_product_id
        program = company.int_store_credit_program_id
        commercial = self.partner_id.commercial_partner_id
        topup = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": commercial.id,
            "invoice_origin": self.name,
            "invoice_line_ids": [(0, 0, {
                "product_id": product.id,
                "quantity": 1,
                "price_unit": amount,
                "name": _("Store credit refund %s", self.name),
            })],
        })
        topup.action_post()
        receivable = (notes | topup).line_ids.filtered(
            lambda line: line.account_id.account_type == "asset_receivable" and not line.reconciled
        )
        if receivable:
            receivable.reconcile()
        card = self.env["loyalty.card"].search([
            ("program_id", "=", program.id),
            ("partner_id", "=", commercial.id),
        ], limit=1)
        if not card:
            card = self.env["loyalty.card"].create({
                "program_id": program.id,
                "partner_id": commercial.id,
            })
        card.points += amount
        self.env["loyalty.history"].create({
            "card_id": card.id,
            "description": _("Refund – %s", self.name),
            "issued": amount,
            "order_model": "sale.order",
            "order_id": self.id,
        })

    def _int_refund_original(self, amount, invoices):
        txs = self.env["payment.transaction"]
        if "transaction_ids" in invoices._fields:
            txs = invoices.transaction_ids.filtered(lambda tx: tx.state == "done")
        if not txs:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=_("Refund %(order)s manually", order=self.name),
                note=_("The payment was not made through a refundable provider. Refund %(amount)s manually.", amount=amount),
                user_id=self.user_id.id or self.env.user.id,
            )
            return
        remaining = amount
        for tx in txs:
            if remaining <= 0:
                break
            chunk = min(remaining, tx.amount)
            tx.sudo().action_refund(amount_to_refund=chunk)
            remaining -= chunk

    def _int_po_error(self, code):
        return {
            "header": _("The spreadsheet needs a header row with a part number and a quantity. Columns such as SKU, Item #, Part Number, Material, or Manufacturer Part Number, and Qty or Quantity, all work."),
            "limit": _("A purchase order upload can contain at most 500 rows."),
            "csv": _("The CSV could not be read. Save it as UTF-8."),
            "sheet": _("This spreadsheet could not be read. Save it as .xlsx or .csv."),
        }.get(code, _("This purchase order could not be read."))

    def _int_po_reason(self, code):
        return {
            "missing_sku": _("The part number is missing."),
            "bad_qty": _("Quantity must be a positive number."),
            "huge": _("Quantity must be 100,000 or less."),
            "unknown": _("Unknown part number or not available."),
            "ambiguous": _("More than one product uses this part number."),
            "missing_qty": _("Quantity is missing."),
            "whole": _("Quantity must be a whole number for this product."),
        }.get(code, code or "")

    def _int_po_catalog(self, website):
        company = website.company_id if website else self.env.company
        products = self.env["product.product"].search([
            ("sale_ok", "=", True),
            "|", ("company_id", "=", False), ("company_id", "=", company.id),
        ]).filtered(lambda product: self._int_product_on_website(product, website))
        catalog = []
        for product in products:
            rounding = product.uom_id.rounding if product.uom_id else 1.0
            catalog.append({
                "id": product.id,
                "default_code": product.default_code or "",
                "barcode": product.barcode or "",
                "name": product.with_context(display_default_code=False).display_name,
                "whole": rounding >= 1,
            })
        return catalog

    def _int_po_public_lines(self, lines):
        public = []
        for line in lines:
            reason = line.get("reason") or ""
            reason_text = self._int_po_reason(reason) if reason in {
                "missing_sku", "bad_qty", "huge", "unknown", "ambiguous", "missing_qty", "whole",
            } else reason
            public.append({
                "sku": line.get("sku") or "",
                "qty": line.get("qty"),
                "product_id": line.get("product_id") or False,
                "name": line.get("name") or "",
                "reason": reason_text,
                "include": bool(line.get("product_id")) and not reason_text,
            })
        return public

    @api.model
    def _int_po_rows_from_xlsx(self, raw):
        try:
            import openpyxl
        except ImportError as exc:
            raise UserError(_("The spreadsheet reader is not available.")) from exc
        try:
            workbook = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            sheet = workbook.active
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        except UserError:
            raise
        except Exception as exc:
            raise UserError(self._int_po_error("sheet")) from exc
        return self._int_po_rows(rows)

    @api.model
    def _int_po_rows_from_csv(self, raw):
        try:
            po_number, parsed = parse_csv_bytes(raw)
        except PoParseError as exc:
            raise UserError(self._int_po_error(exc.code)) from exc
        return po_number, [(row["sku"], row["qty"]) for row in parsed]

    @api.model
    def _int_po_rows(self, rows):
        """Return (po_number, [(sku, qty), ...]) from a sheet of cell values."""
        try:
            po_number, parsed = parse_sheet_rows(rows)
        except PoParseError as exc:
            raise UserError(self._int_po_error(exc.code)) from exc
        return po_number, [(row["sku"], row["qty"]) for row in parsed]

    def _int_po_review_lines(self, parsed, website):
        """Lines a dealer can accept or skip. ``parsed`` is ``[(sku, qty), ...]``."""
        catalog = self._int_po_catalog(website)
        rows = [{"sku": sku, "qty": qty} for sku, qty in parsed]
        return self._int_po_public_lines(match_sheet_rows(rows, catalog))

    def _int_po_line_from_product(self, product, qty=1):
        """One review line for a product the dealer added themselves."""
        product = product.sudo()
        return {
            "sku": product.default_code or "",
            "qty": qty,
            "product_id": product.id,
            "name": product.with_context(display_default_code=False).display_name,
            "reason": "",
            "include": True,
        }

    def _int_po_find_products(self, website, term):
        """Name and SKU matches for adding a line. No price is included."""
        term = " ".join(str(term or "").split())[:60]
        if len(term) < 2:
            return []
        company = website.company_id if website else self.env.company
        candidates = self.env["product.product"].sudo().search([
            ("sale_ok", "=", True),
            ("company_id", "in", [False, company.id] if company else [False]),
            "|", ("name", "ilike", term), ("default_code", "ilike", term),
        ], limit=30)
        found = []
        for product in candidates:
            if not self._int_product_on_website(product, website):
                continue
            found.append({
                "id": product.id,
                "name": product.with_context(display_default_code=False).display_name,
                "sku": product.default_code or "",
                "image": "/web/image/product.product/%s/image_128" % product.id,
            })
            if len(found) == 8:
                break
        return found

    def _int_po_review_from_post(self, lines, post, website):
        """Posted quantities and include checkboxes. Nothing is added to a cart."""
        updated = []
        chosen = []
        problems = []
        for index, line in enumerate(lines or []):
            item = dict(line)
            raw_qty = post.get("qty_%s" % index, item.get("qty"))
            item["include"] = post.get("include_%s" % index) in ("on", "1", "true", "True")
            product = self.env["product.product"].browse(item.get("product_id") or 0).exists()
            if item["include"]:
                if not product or not self._int_product_on_website(product, website):
                    item["reason"] = _("That product is no longer available.")
                    item["include"] = False
                    problems.append(item.get("sku") or _("A line"))
                else:
                    quantity, reason = self._int_po_quantity_for(product, raw_qty)
                    item["qty"] = quantity
                    item["reason"] = reason
                    if reason:
                        problems.append(item.get("sku") or product.display_name)
                    else:
                        chosen.append((product, quantity))
            elif product:
                quantity, reason = self._int_po_quantity_for(product, raw_qty)
                item["qty"] = quantity
                if reason:
                    item["reason"] = reason
            updated.append(item)
        return updated, chosen, problems

    def _int_po_add_product_line(self, lines, product_id, website):
        """Append a product, or add one to the quantity if it is already listed."""
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            return lines, _("That product is not available.")
        product = self.env["product.product"].sudo().browse(product_id).exists()
        if not product or not self._int_product_on_website(product, website):
            return lines, _("That product is not available.")
        for item in lines:
            if item.get("product_id") != product.id:
                continue
            quantity, reason = self._int_po_quantity_for(product, (item.get("qty") or 0) + 1)
            if reason or quantity is None:
                return lines, reason or _("Quantity must be a positive number.")
            item["qty"] = quantity
            item["include"] = True
            item["reason"] = ""
            item["sku"] = product.default_code or item.get("sku") or ""
            item["name"] = product.with_context(display_default_code=False).display_name
            return lines, ""
        if len(lines) >= 500:
            return lines, self._int_po_error("limit")
        return list(lines) + [self._int_po_line_from_product(product)], ""

    def _int_po_edit_review(self, lines, post, website):
        """Quantities, removed lines, and a product added from search."""
        updated, _chosen, _problems = self._int_po_review_from_post(lines, post, website)
        kept = [
            line for index, line in enumerate(updated)
            if not post.get("remove_%s" % index)
        ]
        if not post.get("add_product"):
            return kept, ""
        return self._int_po_add_product_line(kept, post.get("product_id"), website)

    def _int_po_sheet_preview(self, raw, row_limit=8, col_limit=6):
        """The top of an uploaded spreadsheet, for the small preview."""
        import openpyxl
        workbook = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            preview = []
            for row in workbook.active.iter_rows(values_only=True, max_row=row_limit):
                cells = []
                for value in list(row)[:col_limit]:
                    cells.append("" if value is None else str(value).strip()[:40])
                if any(cells):
                    preview.append(cells)
            return preview
        finally:
            workbook.close()

    def _int_po_text_preview(self, raw, line_limit=12):
        """The top of an uploaded CSV."""
        text = raw.decode("utf-8-sig", errors="replace")
        lines = [line[:200] for line in text.splitlines()[:line_limit]]
        return "\n".join(lines)[:1500]

    def _int_po_review_from_text(self, text, website):
        catalog = self._int_po_catalog(website)
        try:
            po_number, lines = match_pdf_text(text, catalog)
        except PoParseError as exc:
            raise UserError(self._int_po_error(exc.code)) from exc
        return po_number, self._int_po_public_lines(lines)

    def _int_po_anthropic_key(self):
        """The AI settings key, then the website purchase-order key."""
        params = self.env["ir.config_parameter"].sudo()
        for name in ("ai.anthropic_key", "int_sale.anthropic_api_key"):
            value = (params.get_param(name) or "").strip()
            if value:
                return value
        return (os.getenv("ODOO_AI_ANTHROPIC_TOKEN") or "").strip()

    def _int_po_claude_blocks(self, raw, filename):
        """File blocks for a PDF or photo, or the cells of a spreadsheet."""
        blocks = file_blocks(raw, filename)
        if blocks:
            return blocks
        extension = str(filename or "").lower().rsplit(".", 1)[-1]
        if extension == "csv":
            return text_blocks(self._int_po_csv_text(raw))
        if extension == "xlsx":
            return text_blocks(self._int_po_sheet_text(raw))
        return []

    def _int_po_csv_text(self, raw):
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return ""

    def _int_po_sheet_text(self, raw):
        """Cell text for Claude. An .xlsx file itself is not a document it can read."""
        try:
            import openpyxl
            workbook = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception:
            return ""
        try:
            lines = []
            for index, row in enumerate(workbook.active.iter_rows(values_only=True)):
                if index >= 500:
                    break
                cells = []
                for value in list(row)[:20]:
                    cells.append("" if value is None else str(value).replace("\t", " ").replace("\n", " ").strip()[:200])
                if any(cells):
                    lines.append("\t".join(cells))
            return "\n".join(lines)
        except Exception:
            return ""
        finally:
            workbook.close()

    def _int_po_from_claude(self, raw, filename, website):
        """Review lines from Claude, or None so the built-in reader can run."""
        key = self._int_po_anthropic_key()
        if not key:
            return None
        blocks = self._int_po_claude_blocks(raw, filename)
        if not blocks:
            return None
        try:
            result = read_purchase_order(blocks, key)
        except PoReadError as exc:
            _logger.warning("Purchase order upload could not be read by Claude (%s).", exc)
            return None
        if not result["lines"]:
            return None
        return self._int_po_review_from_model(result, website)

    def _int_po_review_from_model(self, result, website):
        """Match Claude's JSON to the catalog. A description can supply the part number."""
        catalog = self._int_po_catalog(website)
        prepared = []
        for line in result["lines"][:500]:
            sku = (line.get("sku") or "").strip()
            description = (line.get("description") or "").strip()
            prepared.append({
                "sku": sku or description,
                "qty": line.get("qty"),
                "fallback": description if sku and description and description != sku else "",
            })
        matched = match_sheet_rows(
            [{"sku": item["sku"], "qty": item["qty"]} for item in prepared],
            catalog,
        )
        fixed = []
        for item, line in zip(prepared, matched):
            if line.get("reason") == "unknown" and item["fallback"]:
                again = match_sheet_rows([{"sku": item["fallback"], "qty": item["qty"]}], catalog)
                if again and not again[0].get("reason"):
                    line = again[0]
            fixed.append(line)
        public = self._int_po_public_lines(fixed)
        by_id = {product["id"]: product for product in catalog}
        for line in public:
            product = by_id.get(line.get("product_id"))
            if product and product.get("default_code"):
                line["sku"] = product["default_code"]
        return (result.get("po_number") or "").strip()[:80], public

    def _int_po_text_from_pdf(self, raw):
        reader = None
        try:
            from pypdf import PdfReader
            reader = PdfReader
        except ImportError:
            try:
                from PyPDF2 import PdfReader
                reader = PdfReader
            except ImportError:
                return ""
        try:
            document = reader(io.BytesIO(raw))
            pages = []
            for page in document.pages:
                snippets = self._int_po_pdf_snippets(page)
                if snippets:
                    pages.append(join_positioned_text(snippets))
                else:
                    pages.append(page.extract_text() or "")
            return "\n".join(pages)
        except Exception:
            return ""

    def _int_po_pdf_snippets(self, page):
        """``(x, y, text)`` for each text run, in page coordinates."""
        found = []

        def visitor(text, cm, tm, font_dict, font_size):
            if not text or not str(text).strip():
                return
            try:
                a, b, c, d, e, f = cm
                x = a * tm[4] + c * tm[5] + e
                y = b * tm[4] + d * tm[5] + f
            except (TypeError, ValueError, IndexError):
                return
            found.append((x, y, text))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            return []
        ys = {round(y, 1) for _x, y, _text in found}
        if len(found) > 3 and len(ys) < 2:
            return []
        return found

    def _int_po_join_rows(self, snippets):
        """One string per visual row. ``snippets`` are ``(x, y, text)``."""
        return join_positioned_text(snippets)

    def _int_po_quantity_for(self, product, raw):
        """A quantity the cart will accept for this product, or an error string."""
        quantity, code = parse_quantity(raw)
        if code:
            return None, self._int_po_reason(code)
        rounding = product.uom_id.rounding if product.uom_id else 1.0
        if rounding >= 1 and float_compare(quantity, round(quantity), precision_rounding=1.0) != 0:
            return None, self._int_po_reason("whole")
        return quantity, ""

    def _int_match_po_rows(self, parsed, website):
        added = []
        rejected = []
        for line in self._int_po_review_lines(parsed, website):
            if line["product_id"] and not line["reason"]:
                added.append((self.env["product.product"].browse(line["product_id"]), line["qty"]))
            else:
                rejected.append((line["sku"], line["reason"]))
        return added, rejected

    def _int_export_csv(self):
        buffer = io.StringIO()
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow(self._int_export_header())
        writer.writerows(self._int_export_rows())
        return buffer.getvalue().encode("utf-8")

    def _int_export_xlsx(self):
        import xlsxwriter
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        sheet = workbook.add_worksheet("Orders")
        for column, title in enumerate(self._int_export_header()):
            sheet.write(0, column, title)
        for row_index, row in enumerate(self._int_export_rows(), start=1):
            for column, value in enumerate(row):
                sheet.write(row_index, column, value)
        workbook.close()
        return buffer.getvalue()

    def _int_po_template_xlsx(self):
        import xlsxwriter
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        sheet = workbook.add_worksheet("PO")
        sheet.write(0, 0, "PO Number")
        sheet.write(2, 0, "SKU")
        sheet.write(2, 1, "Qty")
        workbook.close()
        return buffer.getvalue()


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _int_is_product_line(self):
        """A physical product the dealer ordered. Shipping, coupon and discount
        lines, down payments, sections, notes, services and combo headers are not.
        Same rule as the Help & Feedback return form."""
        self.ensure_one()
        product = self.product_id
        if self.display_type or not product or product.type != "consu":
            return False
        return not self._int_is_charge_line()

    def _int_is_favorite_line(self):
        """A line a favorite order copies: a product the dealer picked, not
        shipping, a discount, a down payment, a section or a note."""
        self.ensure_one()
        return bool(self.product_id) and not self.display_type and not self._int_is_charge_line()

    def _int_is_charge_line(self):
        """Shipping, a down payment, or a discount or coupon line: not something
        the dealer picked from the shop. A free-product reward is a real item."""
        self.ensure_one()
        if self.is_downpayment or self._is_delivery():
            return True
        return bool("reward_id" in self._fields and self.reward_id and self.reward_id.reward_type != "product")
