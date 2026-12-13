import base64
import csv
import io
import logging
import os
from datetime import datetime, time

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from .victron_claude import (
    SHEET_TYPES,
    VictronReadError,
    _mask,
    classify_victron_document,
    document_kind,
    is_image,
    mimetype_for,
    order_from_document,
    packing_from_document,
    read_serial_columns,
    read_victron_document,
    serials_from_columns,
)
from .victron_proforma import VictronProformaError, parse_victron_proforma, proforma_text_from_pdf
from .victron_receipt import (
    VictronReceiptError,
    order_number_from_filename,
    parse_victron_packing_list,
    parse_victron_serials,
)
from .victron_upload import classify_victron_file, order_number_in_ref

_logger = logging.getLogger(__name__)

ACTIVITY_SUMMARY = "Finish PO and send to Victron"
BACKORDER_ACTIVITY_SUMMARY = "Review backorder PO"


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    int_victron_rfq = fields.Boolean(
        string="Victron Shortfall",
        copy=False,
        index=True,
        help="Drafted automatically for the part of a sales order the warehouse could not fill.",
    )
    int_backorder_po = fields.Boolean(
        string="Backorder",
        copy=False,
        index=True,
        help="Drafted automatically for items that were out of stock with us and Victron when "
             "the customer ordered. Kept apart from the Victron shortfall RFQs.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        self.env["product.template"]._int_victron_clear_po_cache()
        return orders

    def write(self, vals):
        result = super().write(vals)
        if {"state", "int_victron_rfq", "partner_id"} & set(vals):
            self.env["product.template"]._int_victron_clear_po_cache()
        return result

    def _int_victron_schedule_activity(self, user):
        """One open to-do per RFQ. A finished to-do is reopened when new lines arrive."""
        if not user:
            _logger.warning("Victron RFQ %s has no buyer; no activity was scheduled.", self.mapped("name"))
            return
        summary = self.env._(ACTIVITY_SUMMARY)
        note = self.env._(
            "Review the quantities and price, confirm Victron can still fill this, "
            "then confirm the purchase order. Nothing has been sent to Victron."
        )
        for order in self:
            order.user_id = user
            open_activity = order.activity_ids.filtered(
                lambda activity: activity.user_id == user and activity.summary == summary
            )
            if open_activity:
                continue
            order.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=summary,
                note=note,
                user_id=user.id,
            )

    @api.model
    def _int_victron_add_shortfalls(self, plan):
        """Add ``plan`` (sale line id, quantity) onto a draft Victron RFQ.

        Lines from several sales orders share one draft until someone confirms it.
        Confirming the RFQ is the manual check before anything is ordered.
        """
        if not plan:
            return self.browse()
        vendor, buyer = self.env["sale.order"]._int_victron_parties()
        lines = self.env["sale.order.line"].browse([line_id for line_id, _qty in plan]).exists()
        if not vendor:
            _logger.warning(
                "Victron RFQ skipped for %s: set the vendor under Inventory → Settings → Victron E-Order.",
                lines.order_id.mapped("name"),
            )
            for order in lines.order_id:
                order.message_post(
                    body=order.env._(
                        "Units that Victron has to supply were not put on a purchase order. "
                        "Set the Victron vendor under Inventory → Settings → Victron E-Order."
                    ),
                    subtype_xmlid="mail.mt_note",
                )
            return self.browse()

        qty_by_line = dict(plan)
        created = self.browse()
        touched = self.browse()
        for company in lines.company_id:
            company_lines = lines.filtered(lambda line: line.company_id == company)
            domain = [
                ("int_victron_rfq", "=", True),
                ("state", "=", "draft"),
                ("partner_id", "=", vendor.id),
                ("company_id", "=", company.id),
            ]
            if buyer:
                domain.append(("user_id", "=", buyer.id))
            po = self.search(domain, limit=1, order="id desc")
            if not po:
                warehouse = company_lines.order_id.warehouse_id[:1] or self.env["stock.warehouse"].search(
                    [("company_id", "=", company.id)], limit=1
                )
                po = self.with_company(company).create({
                    "partner_id": vendor.id,
                    "company_id": company.id,
                    "user_id": buyer.id if buyer else False,
                    "int_victron_rfq": True,
                    "origin": ", ".join(company_lines.order_id.mapped("name")),
                    "picking_type_id": warehouse.in_type_id.id,
                })
                created |= po
            touched |= po
            origins = set(filter(None, (po.origin or "").split(", ")))
            for line in company_lines:
                qty = qty_by_line.get(line.id) or 0.0
                if qty <= 0:
                    continue
                existing = po.order_line.filtered(
                    lambda item: item.int_source_sale_line_id == line and not item.display_type
                )
                if existing:
                    existing.product_qty += qty
                else:
                    self.env["purchase.order.line"].create({
                        "order_id": po.id,
                        "product_id": line.product_id.id,
                        "product_qty": qty,
                        "product_uom_id": line.product_id.uom_id.id,
                        "int_source_sale_line_id": line.id,
                    })
                origins.add(line.order_id.name)
            po.origin = ", ".join(sorted(origins))
        self.env["product.template"]._int_victron_clear_po_cache()
        touched._int_victron_schedule_activity(buyer)
        _logger.info(
            "Victron RFQ %s updated for %s.",
            touched.mapped("name"),
            lines.order_id.mapped("name"),
        )
        return created or touched

    @api.model
    def _int_backorder_vendor(self, product, victron_vendor):
        """The product's main vendor, otherwise Victron for products with a Victron SKU."""
        seller = product.seller_ids.filtered(
            lambda info: info.partner_id and (not info.product_id or info.product_id == product)
        )[:1]
        if seller:
            return seller.partner_id
        if product.product_tmpl_id.sudo().victron_sku and victron_vendor:
            return victron_vendor
        return self.env["res.partner"]

    @api.model
    def _int_add_backorders(self, sale_lines):
        """Put Backorder sale lines on one shared draft backorder PO per vendor and company."""
        victron_vendor, victron_buyer = self.env["sale.order"]._int_victron_parties()
        groups = {}
        missing = self.env["sale.order.line"]
        for line in sale_lines.filtered(lambda item: item.int_backorder and item.product_uom_qty):
            vendor = self._int_backorder_vendor(line.product_id.with_company(line.company_id), victron_vendor)
            if not vendor:
                missing |= line
                continue
            groups.setdefault((line.company_id, vendor), self.env["sale.order.line"])
            groups[(line.company_id, vendor)] |= line
        for order in missing.order_id:
            names = ", ".join(missing.filtered(lambda item: item.order_id == order).product_id.mapped("display_name"))
            order.message_post(
                body=order.env._(
                    "No backorder purchase order was drafted for %(products)s: the product has no "
                    "vendor. Add a vendor on the product's Purchase tab, then order it by hand.",
                    products=names,
                ),
                subtype_xmlid="mail.mt_note",
            )
        touched = self.browse()
        for (company, vendor), lines in groups.items():
            buyer = vendor.buyer_id or victron_buyer
            po = self.search([
                ("int_backorder_po", "=", True),
                ("state", "=", "draft"),
                ("partner_id", "=", vendor.id),
                ("company_id", "=", company.id),
            ], limit=1, order="id desc")
            if not po:
                warehouse = lines.order_id.warehouse_id[:1] or self.env["stock.warehouse"].search(
                    [("company_id", "=", company.id)], limit=1
                )
                po = self.with_company(company).create({
                    "partner_id": vendor.id,
                    "company_id": company.id,
                    "user_id": buyer.id if buyer else False,
                    "int_backorder_po": True,
                    "origin": ", ".join(lines.order_id.mapped("name")),
                    "picking_type_id": warehouse.in_type_id.id,
                })
            origins = set(filter(None, (po.origin or "").split(", ")))
            for line in lines:
                qty = line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
                existing = po.order_line.filtered(
                    lambda item: item.int_source_sale_line_id == line and not item.display_type
                )
                if existing:
                    existing.product_qty += qty
                else:
                    self.env["purchase.order.line"].create({
                        "order_id": po.id,
                        "product_id": line.product_id.id,
                        "product_qty": qty,
                        "product_uom_id": line.product_id.uom_id.id,
                        "int_source_sale_line_id": line.id,
                    })
                origins.add(line.order_id.name)
            po.origin = ", ".join(sorted(origins))
            touched |= po
            if buyer:
                po._int_backorder_schedule_activity(buyer)
        return touched

    def _int_backorder_schedule_activity(self, user):
        summary = self.env._(BACKORDER_ACTIVITY_SUMMARY)
        note = self.env._(
            "Customers ordered these while they were out of stock with us and our suppliers. "
            "Check quantities and price, then confirm the purchase order. Nothing has been sent."
        )
        for order in self:
            if order.activity_ids.filtered(lambda act: act.user_id == user and act.summary == summary):
                continue
            order.activity_schedule("mail.mail_activity_data_todo", summary=summary, note=note, user_id=user.id)

    @api.model
    def _int_backorder_drop_lines(self, sale_lines):
        """Take cancelled backorder lines off draft POs. A confirmed PO gets a note to review."""
        lines = self.env["purchase.order.line"].search([
            ("int_source_sale_line_id", "in", sale_lines.ids),
            ("order_id.int_backorder_po", "=", True),
            ("order_id.state", "!=", "cancel"),
        ])
        draft_lines = lines.filtered(lambda line: line.order_id.state in ("draft", "sent"))
        confirmed = lines - draft_lines
        draft_orders = draft_lines.order_id
        draft_lines.unlink()
        draft_orders.filtered(lambda order: not order.order_line).unlink()
        for order in confirmed.order_id:
            order.message_post(
                body=order.env._(
                    "A customer cancelled backordered items on this purchase: %(orders)s. "
                    "Review the quantities with the vendor.",
                    orders=", ".join(sale_lines.order_id.mapped("name")),
                ),
                subtype_xmlid="mail.mt_note",
            )
        return confirmed

    @api.model
    def _int_backorder_confirmed_lines(self, sale_lines):
        """Backorder sale lines whose purchase is already confirmed with the vendor."""
        lines = self.env["purchase.order.line"].sudo().search([
            ("int_source_sale_line_id", "in", sale_lines.ids),
            ("order_id.int_backorder_po", "=", True),
            ("order_id.state", "in", ("purchase", "done")),
        ])
        return lines.int_source_sale_line_id

    @api.model
    def _int_victron_on_sale_cancel(self, orders):
        """Drop draft lines that belonged to a cancelled sale. Leave a confirmed PO alone."""
        sources = orders.order_line
        if not sources:
            return
        self._int_backorder_drop_lines(sources.filtered("int_backorder"))
        lines = self.env["purchase.order.line"].search([
            ("int_source_sale_line_id", "in", sources.ids),
            ("order_id.int_victron_rfq", "=", True),
        ])
        draft_lines = lines.filtered(lambda line: line.order_id.state in ("draft", "sent"))
        confirmed = lines - draft_lines
        draft_orders = draft_lines.order_id
        draft_lines.unlink()
        empty = draft_orders.filtered(lambda order: not order.order_line)
        empty.unlink()
        for order in confirmed.order_id:
            order.message_post(
                body=order.env._(
                    "A sales order that this purchase was covering has been cancelled. "
                    "Review the quantities before sending it to Victron."
                ),
                subtype_xmlid="mail.mt_note",
            )
        self.env["product.template"]._int_victron_clear_po_cache()
        if draft_orders - empty:
            _buyer = draft_orders.user_id[:1]
            (draft_orders - empty)._int_victron_schedule_activity(_buyer)

    @api.model
    def _int_victron_anthropic_key(self):
        """The Anthropic key from AI settings, then the website purchase-order key."""
        params = self.env["ir.config_parameter"].sudo()
        for name in ("ai.anthropic_key", "int_sale.anthropic_api_key"):
            value = (params.get_param(name) or "").strip()
            if value:
                return value
        return (os.getenv("ODOO_AI_ANTHROPIC_TOKEN") or "").strip()

    @api.model
    def _int_victron_is_sheet(self, filename):
        name = str(filename or "").lower()
        return any(name.endswith(extension) for extension in SHEET_TYPES)

    @api.model
    def _int_victron_sheet_rows(self, raw, filename):
        """The cells of a CSV or the first sheet of an .xlsx file, as lists of strings."""
        if str(filename or "").lower().endswith(".xlsx"):
            try:
                import openpyxl
                book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            except Exception:
                return []
            try:
                return [
                    ["" if value is None else str(value) for value in row]
                    for row in book.active.iter_rows(values_only=True)
                ][:5000]
            finally:
                book.close()
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [row for row in csv.reader(io.StringIO(text), dialect)][:5000]

    @api.model
    def _int_victron_sheet_text(self, rows):
        """Spreadsheet cells for Claude, with long values such as private keys blanked out."""
        return "\n".join("\t".join(_mask(cell) for cell in row) for row in rows if any(row))

    @api.model
    def _int_victron_claude_document(self, raw, filename, key):
        """Claude's JSON for a PDF, photo, or spreadsheet that is a Victron document."""
        sheet_text = ""
        if self._int_victron_is_sheet(filename):
            sheet_text = self._int_victron_sheet_text(self._int_victron_sheet_rows(raw, filename))
        return read_victron_document(raw, filename, key, sheet_text=sheet_text)

    @api.model
    def _int_classify_victron_upload(self, raw, filename):
        """``proforma``, ``packing``, ``serials``, or None for a file that is not from Victron.

        Victron's usual layouts are recognised by their wording without a request.
        Any other PDF, photo, or spreadsheet is shown to Claude, so a new layout,
        a scan, or a photo is still recognised. The reading itself is always Claude's.
        """
        raw = raw or b""
        key = self._int_victron_anthropic_key()
        try:
            kind = classify_victron_file(raw, filename)
        except (VictronProformaError, VictronReceiptError):
            if not key:
                raise
            kind = None
        if kind or not key:
            return kind
        try:
            if self._int_victron_is_sheet(filename):
                return document_kind(read_serial_columns(self._int_victron_sheet_rows(raw, filename), filename, key))
            if raw.startswith(b"%PDF") or is_image(raw, filename):
                return document_kind(classify_victron_document(raw, filename, key))
        except VictronReadError as exc:
            _logger.warning("Claude could not classify %s (%s).", filename, exc)
        return None

    @api.model
    def _int_read_victron_purchase_pdf(self, raw, filename):
        """A proforma, order confirmation, or invoice, read by Claude.

        The built-in reader is used only when there is no Anthropic key or Claude
        cannot be reached, and it reads Victron's usual PDF layouts only.
        """
        key = self._int_victron_anthropic_key()
        if key:
            try:
                return order_from_document(self._int_victron_claude_document(raw, filename, key))
            except VictronReadError as exc:
                _logger.warning("Victron purchase document was not read by Claude (%s).", exc)
        if not (raw or b"").startswith(b"%PDF"):
            raise VictronProformaError(self.env._(
                "Only a PDF can be read without an Anthropic API key, and Claude could not read this file."
            ))
        return parse_victron_proforma(proforma_text_from_pdf(raw))

    @api.model
    def _int_read_victron_packing_pdf(self, raw, filename):
        """A packing list, read by Claude. The built-in reader is the fallback for PDFs."""
        key = self._int_victron_anthropic_key()
        if key:
            try:
                return packing_from_document(self._int_victron_claude_document(raw, filename, key))
            except VictronReadError as exc:
                _logger.warning("Victron packing list was not read by Claude (%s).", exc)
        if not (raw or b"").startswith(b"%PDF"):
            raise VictronReceiptError(self.env._(
                "Only a PDF can be read without an Anthropic API key, and Claude could not read this file."
            ))
        return parse_victron_packing_list(proforma_text_from_pdf(raw))

    @api.model
    def _int_read_victron_serial_file(self, raw, filename):
        """``(serials, order_number, shipment_number)`` from a serial file in any layout.

        Claude sees the first rows with long values blanked out and names the
        columns. Every row, private keys included, is then read here in Odoo.
        """
        order_number, shipment_number = order_number_from_filename(filename)
        key = self._int_victron_anthropic_key()
        if key:
            try:
                rows = self._int_victron_sheet_rows(raw, filename)
                columns = read_serial_columns(rows, filename, key)
                serials = serials_from_columns(rows, columns)
                return (
                    serials,
                    order_number or "".join(ch for ch in columns.get("order_number") or "" if ch.isdigit()),
                    shipment_number or "".join(ch for ch in columns.get("shipment_number") or "" if ch.isdigit()),
                )
            except VictronReadError as exc:
                _logger.warning("Victron serial file was not read by Claude (%s).", exc)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        return parse_victron_serials(text), order_number, shipment_number

    @api.model
    def _int_product_for_victron_sku(self, sku):
        """The one product with this Victron part number, or an empty record."""
        sku = (sku or "").strip()
        if not sku:
            return self.env["product.product"]
        products = self.env["product.product"].search([
            "|",
            ("product_tmpl_id.victron_sku", "=ilike", sku),
            ("default_code", "=ilike", sku),
        ])
        key = sku.upper()
        exact = products.filtered(
            lambda product: (product.product_tmpl_id.victron_sku or "").strip().upper() == key
            or (product.default_code or "").strip().upper() == key
        )
        if len(exact) == 1:
            return exact
        if len(products) == 1:
            return products
        return self.env["product.product"]

    @api.model
    def _int_create_from_victron_proforma(self, parsed, filename, raw):
        """Draft a purchase order from a parsed Victron proforma. Nothing is sent."""
        vendor, buyer = self.env["sale.order"]._int_victron_parties()
        if not vendor:
            raise UserError(self.env._(
                "Set the Victron vendor under Inventory → Settings → Victron E-Order "
                "before uploading a proforma."
            ))
        company = self.env.company
        order_number = parsed["order_number"]
        existing = self.search([
            ("partner_id", "=", vendor.id),
            ("partner_ref", "=", order_number),
            ("company_id", "=", company.id),
            ("state", "!=", "cancel"),
        ], limit=1)
        if existing:
            raise UserError(self.env._(
                "Victron order %(number)s is already %(po)s.",
                number=order_number,
                po=existing.name,
            ))
        matched = []
        unmatched = []
        for item in parsed["lines"]:
            product = self._int_product_for_victron_sku(item["sku"])
            if product:
                matched.append((item, product))
            else:
                unmatched.append(item)
        if not matched:
            raise UserError(self.env._(
                "None of the part numbers on Victron order %(number)s are products in Odoo.",
                number=order_number,
            ))
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
        order_day = parsed["order_date"] or fields.Date.context_today(self)
        values = {
            "partner_id": vendor.id,
            "company_id": company.id,
            "partner_ref": order_number,
            "origin": "Victron %s" % order_number,
            "date_order": datetime.combine(order_day, time(12, 0)),
            "user_id": buyer.id if buyer else self.env.user.id,
        }
        if warehouse and warehouse.in_type_id:
            values["picking_type_id"] = warehouse.in_type_id.id
        po = self.with_company(company).create(values)
        lines = self.env["purchase.order.line"].with_company(company).with_context(import_file=True)
        for item, product in matched:
            lines.create({
                "order_id": po.id,
                "product_id": product.id,
                "name": item["name"],
                "product_qty": item["qty"],
                "product_uom_id": product.uom_id.id,
                "price_unit": item["price"],
                "date_planned": datetime.combine(item["date"], time(12, 0)),
                "tax_ids": [Command.clear()],
            })
        if raw:
            attachment = self.env["ir.attachment"].create({
                "name": filename or "Victron %s.pdf" % order_number,
                "datas": base64.b64encode(raw).decode(),
                "res_model": "purchase.order",
                "res_id": po.id,
                "mimetype": mimetype_for(raw, filename),
            })
        else:
            attachment = self.env["ir.attachment"]
        if parsed.get("document") == "invoice":
            bits = [self.env._(
                "Imported from Victron invoice %(invoice)s for order %(number)s. Nothing has been sent to Victron.",
                invoice=parsed.get("invoice_number") or "—",
                number=order_number,
            )]
            if parsed.get("your_order"):
                bits.append(self.env._("Your order number: %s.", parsed["your_order"]))
        else:
            bits = [self.env._(
                "Imported from Victron proforma %(number)s. Nothing has been sent to Victron.",
                number=order_number,
            )]
        if parsed.get("payment_terms"):
            bits.append(self.env._("Payment terms: %s.", parsed["payment_terms"]))
        if parsed.get("ship_terms"):
            bits.append(self.env._("Ship terms: %s.", parsed["ship_terms"]))
        body = Markup("<p>%s</p>") % Markup(" ").join(escape(bit) for bit in bits)
        if unmatched:
            items = Markup("").join(
                Markup("<li>%s — %s, qty %s at %s</li>") % (
                    escape(item["sku"]), escape(item["name"]), item["qty"], item["price"],
                )
                for item in unmatched
            )
            body += Markup(
                "<p>%s</p><ul>%s</ul>"
            ) % (
                escape(self.env._(
                    "These lines are not products in Odoo, so they were left off this purchase order:"
                )),
                items,
            )
        po.message_post(
            body=body,
            attachment_ids=attachment.ids,
            subtype_xmlid="mail.mt_note",
        )
        po._int_victron_schedule_activity(buyer)
        return po

    def _int_victron_action_for_attachments(self, attachment_ids):
        """The preview for a Victron proforma or packing list, or None for any other file."""
        attachments = self.env["ir.attachment"].browse(attachment_ids).exists()
        victron = []
        other = False
        for attachment in attachments:
            raw = base64.b64decode(attachment.datas or b"")
            if len(raw) > 15 * 1024 * 1024:
                raise UserError(self.env._("That file is too large."))
            try:
                kind = self._int_classify_victron_upload(raw, attachment.name)
            except (VictronProformaError, VictronReceiptError) as exc:
                raise UserError(str(exc)) from exc
            if kind:
                victron.append((attachment.name, raw, kind))
            else:
                other = True
        if not victron:
            return None
        if other:
            raise UserError(self.env._(
                "Upload the Victron file on its own. A vendor bill is a separate upload."
            ))
        return self._int_victron_upload_action(victron)

    def create_document_from_attachment(self, attachment_ids):
        """The Upload button beside New. A Victron PDF is not a vendor bill."""
        return self.action_int_upload_purchase_document(attachment_ids)

    def action_int_upload_purchase_document(self, attachment_ids):
        action = self._int_victron_action_for_attachments(attachment_ids)
        if action:
            return action
        return super().create_document_from_attachment(attachment_ids)

    def action_int_route_uploaded_files(self, attachment_ids):
        """Upload Bill. A Victron file uses the same preview. Anything else stays a vendor bill."""
        action = self._int_victron_action_for_attachments(attachment_ids)
        if action:
            return action
        return self.action_create_invoice(attachment_ids)

    def _int_victron_upload_action(self, files):
        """Open the preview for these already classified ``(name, raw, kind)`` files."""
        kinds = {kind for _name, _raw, kind in files}
        if "proforma" in kinds:
            if kinds != {"proforma"} or len(files) != 1:
                raise UserError(self.env._(
                    "Upload one proforma at a time, without a packing list or serial file."
                ))
            name, raw, _kind = files[0]
            wizard = self.env["int.victron.proforma.wizard"].create({
                "data_file": base64.b64encode(raw).decode(),
                "filename": name,
            })
            return wizard.action_read()
        return self._int_open_shipment_upload(files)

    def _int_open_shipment_upload(self, files):
        packing = [item for item in files if item[2] == "packing"]
        serials = [item for item in files if item[2] == "serials"]
        if len(packing) > 1 or len(serials) > 1 or (not packing and not serials):
            raise UserError(self.env._(
                "Upload one packing list and, if the serials are not on it, one serial file."
            ))
        order_number = ""
        if packing:
            try:
                parsed = self._int_read_victron_packing_pdf(packing[0][1], packing[0][0])
            except (VictronProformaError, VictronReceiptError) as exc:
                raise UserError(str(exc)) from exc
            order_number = parsed["order_number"]
        else:
            try:
                _serials, order_number, _shipment = self._int_read_victron_serial_file(
                    serials[0][1], serials[0][0],
                )
            except VictronReceiptError as exc:
                raise UserError(str(exc)) from exc
            if not order_number:
                raise UserError(self.env._(
                    "Name the serial file with the Victron order number, like serials_8829674_26098528.csv, "
                    "or upload the packing list with it."
                ))
        picking = self._int_receipt_for_victron_order(order_number)
        values = {"picking_id": picking.id}
        if packing:
            values["packing_file"] = base64.b64encode(packing[0][1]).decode()
            values["packing_filename"] = packing[0][0]
        if serials:
            values["serial_file"] = base64.b64encode(serials[0][1]).decode()
            values["serial_filename"] = serials[0][0]
        wizard = self.env["int.victron.receipt.wizard"].create(values)
        return wizard.action_read()

    def _int_receipt_for_victron_order(self, order_number):
        vendor, _buyer = self.env["sale.order"]._int_victron_parties()
        if not vendor:
            raise UserError(self.env._(
                "Set the Victron vendor under Inventory → Settings → Victron E-Order "
                "before uploading a packing list."
            ))
        orders = self.search([
            ("partner_id", "=", vendor.id),
            ("company_id", "in", self.env.companies.ids),
            ("state", "!=", "cancel"),
            ("partner_ref", "ilike", order_number),
        ]).filtered(lambda order: order_number_in_ref(order.partner_ref, order_number))
        if not orders:
            raise UserError(self.env._(
                "There is no purchase order for Victron order %(number)s. Upload the proforma first.",
                number=order_number,
            ))
        if len(orders) > 1:
            names = ", ".join(orders.mapped("name"))
            raise UserError(self.env._(
                "More than one purchase order has Victron order %(number)s (%(orders)s).",
                number=order_number,
                orders=names,
            ))
        order = orders[0]
        if order.state not in ("purchase", "done"):
            raise UserError(self.env._(
                "Confirm %(po)s first. The packing list fills the receipt, and the receipt "
                "is created when the purchase order is confirmed.",
                po=order.name,
            ))
        pickings = order.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "incoming" and picking.state not in ("done", "cancel")
        )
        if not pickings:
            raise UserError(self.env._(
                "%(po)s has no open receipt for this shipment.",
                po=order.name,
            ))
        if len(pickings) > 1:
            raise UserError(self.env._(
                "Victron order %(number)s has more than one open receipt (%(receipts)s). "
                "Open the receipt and upload the packing list there.",
                number=order_number,
                receipts=", ".join(pickings.mapped("name")),
            ))
        return pickings


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    int_source_sale_line_id = fields.Many2one(
        "sale.order.line",
        string="Sales Order Line",
        copy=False,
        index=True,
        ondelete="set null",
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        self.env["product.template"]._int_victron_clear_po_cache()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if {"product_qty", "qty_received", "product_id", "order_id"} & set(vals):
            self.env["product.template"]._int_victron_clear_po_cache()
        return result

    def unlink(self):
        result = super().unlink()
        self.env["product.template"]._int_victron_clear_po_cache()
        return result
