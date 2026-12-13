import base64
import json
from datetime import date, datetime

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from odoo.addons.int_victron_stock.models.victron_proforma import VictronProformaError
from odoo.addons.int_victron_stock.models.victron_receipt import VictronReceiptError
from odoo.addons.int_victron_stock.models.victron_claude import is_image

MAX_PROFORMA_BYTES = 15 * 1024 * 1024


class VictronProformaWizard(models.TransientModel):
    _name = "int.victron.proforma.wizard"
    _description = "Upload a Victron proforma"

    data_file = fields.Binary(string="Victron document")
    filename = fields.Char()
    serial_file = fields.Binary(string="Serial numbers file")
    serial_filename = fields.Char()
    order_number = fields.Char(string="Victron order", readonly=True)
    order_date = fields.Date(string="Order date", readonly=True)
    payment_terms = fields.Char(readonly=True)
    ship_terms = fields.Char(readonly=True)
    stated_total = fields.Monetary(string="Total", readonly=True, currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    line_ids = fields.One2many("int.victron.proforma.wizard.line", "wizard_id")
    parsed_payload = fields.Text(copy=False)
    unmatched_count = fields.Integer(compute="_compute_unmatched_count")

    @api.depends("line_ids.product_id")
    def _compute_unmatched_count(self):
        for wizard in self:
            wizard.unmatched_count = len(wizard.line_ids.filtered(lambda line: not line.product_id))

    def _int_parsed(self):
        self.ensure_one()
        if not self.data_file:
            raise UserError(self.env._("Choose the Victron proforma, order confirmation, or invoice."))
        raw = base64.b64decode(self.data_file)
        if len(raw) > MAX_PROFORMA_BYTES:
            raise UserError(self.env._("That file is too large."))
        orders = self.env["purchase.order"]
        if not (raw.startswith(b"%PDF") or is_image(raw, self.filename) or orders._int_victron_is_sheet(self.filename)):
            raise UserError(self.env._("Upload the Victron document as a PDF, a photo, or a spreadsheet."))
        if self.parsed_payload and self.env.context.get("int_victron_use_cache"):
            return raw, _order_from_cache(self.parsed_payload)
        try:
            parsed = self.env["purchase.order"]._int_read_victron_purchase_pdf(raw, self.filename)
        except VictronProformaError as exc:
            raise UserError(str(exc)) from exc
        self.parsed_payload = _cache_order(parsed)
        return raw, parsed

    def action_read(self):
        self.ensure_one()
        if not self.data_file and not self.serial_file:
            raise UserError(self.env._("Choose a Victron proforma or packing list."))
        raw = base64.b64decode(self.data_file) if self.data_file else b""
        try:
            kind = self.env["purchase.order"]._int_classify_victron_upload(raw, self.filename) if raw else None
        except (VictronProformaError, VictronReceiptError) as exc:
            raise UserError(str(exc)) from exc
        if kind == "proforma" and self.serial_file:
            raise UserError(self.env._("A proforma does not use a serial file."))
        if kind == "proforma":
            return self._int_show_proforma()
        files = []
        if raw:
            if kind is None:
                raise UserError(self.env._("This file is not a Victron proforma, invoice, or packing list."))
            files.append((self.filename or "packing-list.pdf", raw, kind))
        if self.serial_file:
            serial_raw = base64.b64decode(self.serial_file)
            try:
                serial_kind = self.env["purchase.order"]._int_classify_victron_upload(
                    serial_raw, self.serial_filename or "serials.csv",
                )
            except VictronReceiptError as exc:
                raise UserError(str(exc)) from exc
            if serial_kind != "serials":
                raise UserError(self.env._("The second file needs to be the serial number file."))
            files.append((self.serial_filename or "serials.csv", serial_raw, "serials"))
        return self.env["purchase.order"]._int_open_shipment_upload(files)

    def _int_show_proforma(self):
        self.ensure_one()
        _raw, parsed = self._int_parsed()
        self.line_ids.unlink()
        orders = self.env["purchase.order"]
        commands = []
        for item in parsed["lines"]:
            product = orders._int_product_for_victron_sku(item["sku"])
            commands.append(Command.create({
                "nbr": item["nbr"],
                "sku": item["sku"],
                "name": item["name"],
                "quantity": item["qty"],
                "price_unit": item["price"],
                "date_planned": item["date"],
                "amount": item["amount"],
                "product_id": product.id,
            }))
        currency = self.env["res.currency"].with_context(active_test=False).search(
            [("name", "=", parsed["currency"])], limit=1,
        )
        self.write({
            "order_number": parsed["order_number"],
            "order_date": parsed["order_date"],
            "payment_terms": parsed["payment_terms"],
            "ship_terms": parsed["ship_terms"],
            "stated_total": parsed["total"],
            "currency_id": currency.id or self.currency_id.id,
            "line_ids": commands,
        })
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Upload Victron"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def action_create(self):
        self.ensure_one()
        raw, parsed = self.with_context(int_victron_use_cache=True)._int_parsed()
        po = self.env["purchase.order"]._int_create_from_victron_proforma(
            parsed, self.filename, raw,
        )
        return {
            "type": "ir.actions.act_window",
            "name": po.name,
            "res_model": "purchase.order",
            "res_id": po.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }


def _cache_order(parsed):
    def convert(value):
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        if isinstance(value, list):
            return [convert(item) for item in value]
        return value

    return json.dumps(convert(parsed))


def _order_from_cache(payload):
    data = json.loads(payload)

    def restore(value, key=""):
        if key in {"order_date", "date"} and isinstance(value, str) and len(value) >= 10:
            return date.fromisoformat(value[:10])
        if isinstance(value, dict):
            return {item_key: restore(item, item_key) for item_key, item in value.items()}
        if isinstance(value, list):
            return [restore(item) for item in value]
        return value

    return restore(data)


class VictronProformaWizardLine(models.TransientModel):
    _name = "int.victron.proforma.wizard.line"
    _description = "Victron proforma line"
    _order = "nbr, id"

    wizard_id = fields.Many2one("int.victron.proforma.wizard", required=True, ondelete="cascade")
    nbr = fields.Integer(string="Nbr.")
    sku = fields.Char(string="Part number")
    name = fields.Char(string="Description")
    quantity = fields.Float(string="Qty")
    price_unit = fields.Float(string="Price each", digits="Product Price")
    date_planned = fields.Date(string="Planned for")
    amount = fields.Float(string="Amount")
    product_id = fields.Many2one("product.product", string="Product")
