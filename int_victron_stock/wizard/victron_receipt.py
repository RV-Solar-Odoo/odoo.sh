import base64
import json

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from odoo.addons.int_victron_stock.models.victron_proforma import VictronProformaError
from odoo.addons.int_victron_stock.models.victron_receipt import (
    VictronReceiptError,
    merge_victron_serials,
)
from odoo.addons.int_victron_stock.models.victron_claude import is_image, mimetype_for

SHEET_MIMETYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _file_mimetype(raw, filename):
    extension = str(filename or "").lower().rsplit(".", 1)[-1]
    return SHEET_MIMETYPES.get(extension) or mimetype_for(raw, filename)

MAX_BYTES = 15 * 1024 * 1024


class VictronReceiptWizard(models.TransientModel):
    _name = "int.victron.receipt.wizard"
    _description = "Upload a Victron packing list"

    picking_id = fields.Many2one(
        "stock.picking",
        required=True,
        default=lambda self: self.env.context.get("active_id") if self.env.context.get("active_model") == "stock.picking" else False,
    )
    packing_file = fields.Binary(string="Packing list")
    packing_filename = fields.Char()
    serial_file = fields.Binary(string="Serial numbers file")
    serial_filename = fields.Char()
    order_number = fields.Char(string="Victron order", readonly=True)
    shipment_number = fields.Char(string="Shipment", readonly=True)
    line_ids = fields.One2many("int.victron.receipt.wizard.line", "wizard_id")
    parsed_payload = fields.Text(copy=False)
    missing_count = fields.Integer(compute="_compute_missing_count")
    received_note = fields.Char(readonly=True)
    receipt_product_ids = fields.Many2many(
        "product.product",
        compute="_compute_receipt_product_ids",
        string="Products on this receipt",
    )

    @api.depends("line_ids.product_id")
    def _compute_missing_count(self):
        for wizard in self:
            wizard.missing_count = len(wizard.line_ids.filtered(lambda line: not line.product_id))

    @api.depends("picking_id.move_ids.product_id", "picking_id.move_ids.state")
    def _compute_receipt_product_ids(self):
        for wizard in self:
            moves = wizard.picking_id.move_ids.filtered(lambda move: move.state not in ("done", "cancel"))
            wizard.receipt_product_ids = moves.product_id

    def _int_line_products(self):
        """File part number to the product that should be received.

        A corrected part number wins when it matches a line on this receipt.
        Otherwise the product chosen on the line is used.
        """
        self.ensure_one()
        orders = self.env["purchase.order"]
        products = {}
        for line in self.line_ids:
            key = (line.file_sku or line.sku or "").strip()
            if not key:
                continue
            product = line.product_id
            edited = (line.sku or "").strip()
            if edited and edited.upper() != key.upper():
                corrected = orders._int_product_for_victron_sku(edited)
                if corrected and self.picking_id._int_victron_receipt_moves(corrected):
                    product = corrected
            if product and self.picking_id._int_victron_receipt_moves(product):
                products[key] = product
        return products

    def _int_read_files(self):
        self.ensure_one()
        if self.parsed_payload and self.env.context.get("int_victron_use_cache"):
            return self._int_cached_read()
        packing = None
        serials = None
        files = []
        file_order = ""
        file_shipment = ""
        if self.packing_file:
            raw = base64.b64decode(self.packing_file)
            if len(raw) > MAX_BYTES:
                raise UserError(self.env._("That packing list is too large."))
            orders = self.env["purchase.order"]
            if not (raw.startswith(b"%PDF") or is_image(raw, self.packing_filename)
                    or orders._int_victron_is_sheet(self.packing_filename)):
                raise UserError(self.env._("Upload the packing list as a PDF, a photo, or a spreadsheet."))
            try:
                packing = self.env["purchase.order"]._int_read_victron_packing_pdf(
                    raw, self.packing_filename,
                )
            except (VictronReceiptError, VictronProformaError) as exc:
                raise UserError(str(exc)) from exc
            files.append((self.packing_filename or "packing-list.pdf", raw, _file_mimetype(raw, self.packing_filename)))
        if self.serial_file:
            raw = base64.b64decode(self.serial_file)
            if len(raw) > MAX_BYTES:
                raise UserError(self.env._("That serial file is too large."))
            try:
                serials, file_order, file_shipment = self.env["purchase.order"]._int_read_victron_serial_file(
                    raw, self.serial_filename or "serials.csv",
                )
            except VictronReceiptError as exc:
                raise UserError(str(exc)) from exc
            files.append((self.serial_filename or "serials.csv", raw, _file_mimetype(raw, self.serial_filename)))
        if packing is None and serials is None:
            raise UserError(self.env._("Choose the packing list, the serial file, or both."))
        if packing and file_order and packing["order_number"] != file_order:
            raise UserError(self.env._(
                "The packing list is Victron order %(packing)s, but the serial file name says %(serial)s.",
                packing=packing["order_number"],
                serial=file_order,
            ))
        if packing is not None:
            serials = merge_victron_serials(serials, packing.get("serials"))
        elif file_order:
            packing = {
                "order_number": file_order,
                "shipment_number": file_shipment,
                "shipped_via": "",
                "lines": [],
            }
        self.parsed_payload = json.dumps({"packing": packing, "serials": serials}, default=str)
        return packing, serials, files

    def _int_cached_read(self):
        """The preview already read this file. Fill the receipt from that JSON."""
        self.ensure_one()
        saved = json.loads(self.parsed_payload)
        files = []
        if self.packing_file:
            raw = base64.b64decode(self.packing_file)
            files.append((
                self.packing_filename or "packing-list.pdf",
                raw,
                _file_mimetype(raw, self.packing_filename),
            ))
        if self.serial_file:
            raw = base64.b64decode(self.serial_file)
            files.append((
                self.serial_filename or "serials.csv",
                raw,
                _file_mimetype(raw, self.serial_filename),
            ))
        return saved.get("packing"), saved.get("serials"), files

    def _int_preview_lines(self, packing, serials):
        packing_lines = {line["sku"]: line for line in (packing or {}).get("lines") or []}
        serial_map = (serials or {}).get("by_sku") or {}
        skus = list(packing_lines)
        for sku in serial_map:
            if sku not in packing_lines:
                skus.append(sku)
        orders = self.env["purchase.order"]
        moves = self.picking_id.move_ids
        commands = []
        for sku in skus:
            packed = packing_lines.get(sku)
            rows = serial_map.get(sku) or []
            product = orders._int_product_for_victron_sku(sku)
            on_receipt = bool(product and moves.filtered(
                lambda move, product=product: move.product_id == product and move.state not in ("done", "cancel")
            ))
            commands.append(Command.create({
                "file_sku": sku,
                "sku": sku,
                "name": packed["name"] if packed else (product.display_name if product else sku),
                "quantity": packed["qty"] if packed else float(len(rows)),
                "serial_count": len(rows),
                "pallet": packed["pallet"] if packed else "",
                "product_id": product.id if on_receipt else False,
            }))
        return commands

    def _int_received_note(self, serials):
        """Say so when serials in this file are already on a done receipt."""
        self.ensure_one()
        names = list({
            (row.get("serial") or "").strip()
            for row in (serials or {}).get("lines") or []
            if (row.get("serial") or "").strip()
        })
        if not names:
            return False
        done = self.env["stock.move.line"].search([
            ("lot_id.name", "in", names),
            ("state", "=", "done"),
            ("picking_id.picking_type_code", "=", "incoming"),
            ("company_id", "=", self.picking_id.company_id.id),
        ])
        found = set(done.lot_id.mapped("name")) & set(names)
        if not found:
            return False
        return self.env._(
            "%(count)s of the %(total)s serial numbers in this file were already received on %(receipts)s. "
            "This shipment may already be in Odoo.",
            count=len(found),
            total=len(names),
            receipts=", ".join(sorted(set(done.picking_id.mapped("name")))),
        )

    def action_read(self):
        self.ensure_one()
        if not self.picking_id:
            raise UserError(self.env._("Open a receipt first."))
        packing, serials, _files = self._int_read_files()
        self.line_ids.unlink()
        self.write({
            "order_number": (packing or {}).get("order_number") or "",
            "shipment_number": (packing or {}).get("shipment_number") or "",
            "line_ids": self._int_preview_lines(packing, serials),
            "received_note": self._int_received_note(serials),
        })
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Upload Victron Shipment"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def action_apply(self):
        self.ensure_one()
        packing, serials, files = self.with_context(int_victron_use_cache=True)._int_read_files()
        self.picking_id._int_apply_victron_shipment(
            packing, serials, files, products=self._int_line_products(),
        )
        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": self.picking_id.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }


class VictronReceiptWizardLine(models.TransientModel):
    _name = "int.victron.receipt.wizard.line"
    _description = "Victron packing list line"
    _order = "id"

    wizard_id = fields.Many2one("int.victron.receipt.wizard", required=True, ondelete="cascade")
    file_sku = fields.Char(string="File part number")
    sku = fields.Char(string="Part number")
    name = fields.Char(string="Description")
    quantity = fields.Float(string="Qty")
    serial_count = fields.Integer(string="Serials")
    pallet = fields.Char(string="Pallet")
    product_id = fields.Many2one("product.product", string="Receive as")
    receipt_product_ids = fields.Many2many(
        "product.product",
        related="wizard_id.receipt_product_ids",
    )

    @api.onchange("sku")
    def _onchange_sku(self):
        product = self.env["purchase.order"]._int_product_for_victron_sku(self.sku)
        picking = self.wizard_id.picking_id
        if product and picking and picking._int_victron_receipt_moves(product):
            self.product_id = product
        elif (self.sku or "").strip().upper() != (self.file_sku or "").strip().upper():
            self.product_id = False
