import base64

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from odoo.addons.int_victron_stock.models.victron_proforma import (
    VictronProformaError,
    parse_victron_proforma,
    proforma_text_from_pdf,
)

MAX_PROFORMA_BYTES = 15 * 1024 * 1024


class VictronProformaWizard(models.TransientModel):
    _name = "int.victron.proforma.wizard"
    _description = "Upload a Victron proforma"

    data_file = fields.Binary(string="Proforma PDF", required=True)
    filename = fields.Char()
    order_number = fields.Char(string="Victron order", readonly=True)
    order_date = fields.Date(string="Order date", readonly=True)
    payment_terms = fields.Char(readonly=True)
    ship_terms = fields.Char(readonly=True)
    stated_total = fields.Monetary(string="Proforma total", readonly=True, currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    line_ids = fields.One2many("int.victron.proforma.wizard.line", "wizard_id")
    unmatched_count = fields.Integer(compute="_compute_unmatched_count")

    @api.depends("line_ids.product_id")
    def _compute_unmatched_count(self):
        for wizard in self:
            wizard.unmatched_count = len(wizard.line_ids.filtered(lambda line: not line.product_id))

    def _int_parsed(self):
        self.ensure_one()
        if not self.data_file:
            raise UserError(self.env._("Choose the Victron proforma PDF."))
        raw = base64.b64decode(self.data_file)
        if len(raw) > MAX_PROFORMA_BYTES:
            raise UserError(self.env._("That file is too large."))
        if not raw.startswith(b"%PDF"):
            raise UserError(self.env._("Upload the Victron proforma as a PDF."))
        try:
            text = proforma_text_from_pdf(raw)
            parsed = parse_victron_proforma(text)
        except VictronProformaError as exc:
            raise UserError(str(exc)) from exc
        return raw, parsed

    def action_read(self):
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
            "name": self.env._("Upload Victron Proforma"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def action_create(self):
        self.ensure_one()
        raw, parsed = self._int_parsed()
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
