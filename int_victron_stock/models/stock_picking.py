import base64

from markupsafe import Markup, escape

from odoo import models
from odoo.exceptions import UserError

from .victron_receipt import merge_victron_serials


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _add_delivery_cost_to_so(self):
        """A follow-up shipment must not add a second shipping charge.

        Checkout already priced the whole order. The backorder's label is ours to buy.
        """
        self.ensure_one()
        sale = self.sale_id
        if self.backorder_id and sale and sale.order_line.filtered(
            lambda line: line.is_delivery and not line.currency_id.is_zero(line.price_unit)
        ):
            return
        return super()._add_delivery_cost_to_so()

    def _int_victron_receipt_moves(self, product):
        return self.move_ids.filtered(
            lambda move: move.product_id == product and move.state not in ("done", "cancel")
        )

    def _int_victron_lot(self, product, row):
        """The serial for this product, keeping the VRM and OpenPAYGO values from the file."""
        company = self.company_id
        lot = self.env["stock.lot"].search([
            ("product_id", "=", product.id),
            ("name", "=", row["serial"]),
            "|", ("company_id", "=", False), ("company_id", "=", company.id),
        ], limit=1)
        values = {}
        if row.get("vrm"):
            values["int_vrm_portal_id"] = row["vrm"]
        if row.get("starting_code"):
            values["int_openpaygo_starting_code"] = row["starting_code"]
        if row.get("payg_hmac"):
            values["int_payg_hmac"] = row["payg_hmac"]
        if row.get("openpaygo_key"):
            values["int_openpaygo_private_key"] = row["openpaygo_key"]
        if lot:
            if values:
                lot.write(values)
            return lot
        values.update({
            "name": row["serial"],
            "product_id": product.id,
            "company_id": company.id,
        })
        return self.env["stock.lot"].create(values)

    def _int_receive_quantity(self, move, qty):
        lines = move.move_line_ids
        if len(lines) <= 1:
            if lines:
                lines.write({"quantity": qty})
            else:
                self.env["stock.move.line"].create(move._prepare_move_line_vals(quantity=qty))
        else:
            move._set_quantity_done(qty)
        move.picked = True

    def _int_receive_serials(self, move, rows):
        move.move_line_ids.unlink()
        for row in rows:
            lot = self._int_victron_lot(move.product_id, row)
            values = move._prepare_move_line_vals(quantity=1)
            values.update({"lot_id": lot.id, "quantity": 1})
            self.env["stock.move.line"].create(values)
        move.picked = True

    def _int_apply_victron_shipment(self, packing, serials, files):
        """Fill this receipt from a Victron packing list and serial file.

        Products on the receipt that this shipment does not include are set to
        0, so validating puts them on a backorder. The receipt is not validated.
        """
        self.ensure_one()
        if self.state in ("done", "cancel") or self.picking_type_code != "incoming":
            raise UserError(self.env._("Open the incoming receipt for this shipment first."))
        packing = packing or {}
        serials = merge_victron_serials(serials, packing.get("serials")) or {"by_sku": {}}
        order_number = packing.get("order_number") or ""
        shipment_number = packing.get("shipment_number") or ""
        purchases = self.move_ids.purchase_line_id.order_id
        if order_number and purchases:
            refs = [(purchase.partner_ref or "").strip() for purchase in purchases]
            if any(refs) and not any(order_number in ref for ref in refs if ref):
                raise UserError(self.env._(
                    "This file is for Victron order %(order)s, but this receipt is for %(refs)s.",
                    order=order_number,
                    refs=", ".join(ref for ref in refs if ref) or self.name,
                ))
        orders = self.env["purchase.order"]
        received = []
        missing = []
        warnings = []
        touched = self.env["stock.move"]
        skus = []
        for line in packing.get("lines") or []:
            if line["sku"] not in skus:
                skus.append(line["sku"])
        for sku in serials.get("by_sku") or {}:
            if sku not in skus:
                skus.append(sku)
        packing_by_sku = {line["sku"]: line for line in packing.get("lines") or []}
        for sku in skus:
            product = orders._int_product_for_victron_sku(sku)
            packed = packing_by_sku.get(sku)
            rows = (serials.get("by_sku") or {}).get(sku) or []
            label = packed["name"] if packed else sku
            qty = packed["qty"] if packed else float(len(rows))
            if not product:
                missing.append({"sku": sku, "name": label, "qty": qty})
                continue
            moves = self._int_victron_receipt_moves(product)
            if not moves:
                missing.append({"sku": sku, "name": label, "qty": qty})
                continue
            move = moves[0]
            if len(moves) > 1:
                warnings.append(self.env._(
                    "%(sku)s is on more than one line of this receipt. The shipment was put on the first line.",
                    sku=sku,
                ))
            if product.tracking == "serial":
                if not rows:
                    self._int_receive_quantity(move, qty)
                    touched |= move
                    warnings.append(self.env._(
                        "%(sku)s is on the packing list for %(qty)s. The serial file does not include it, so that quantity was kept and no serial numbers were added.",
                        sku=sku,
                        qty=qty,
                    ))
                    received.append({"sku": sku, "name": label, "qty": qty, "serials": 0})
                    continue
                if packed and abs(packed["qty"] - len(rows)) > 0.001:
                    warnings.append(self.env._(
                        "%(sku)s shows %(qty)s on the packing list and %(count)s serial numbers. The serial numbers were received.",
                        sku=sku,
                        qty=packed["qty"],
                        count=len(rows),
                    ))
                self._int_receive_serials(move, rows)
                touched |= move
                received.append({"sku": sku, "name": label, "qty": float(len(rows)), "serials": len(rows)})
                continue
            if rows:
                warnings.append(self.env._(
                    "%(sku)s has %(count)s serial numbers, but the product is not tracked by serial. The quantity was set and the serials were not.",
                    sku=sku,
                    count=len(rows),
                ))
            self._int_receive_quantity(move, qty)
            touched |= move
            received.append({"sku": sku, "name": label, "qty": qty, "serials": 0})
        if not received:
            detail = ", ".join(item["sku"] for item in missing) or self.env._("nothing matched")
            raise UserError(self.env._(
                "None of these products are on this receipt (%(detail)s).",
                detail=detail,
            ))
        held = self.move_ids.filtered(lambda move: move.state not in ("done", "cancel")) - touched
        for move in held:
            self._int_receive_quantity(move, 0)
        self._int_victron_shipment_note(
            order_number, shipment_number, packing.get("shipped_via") or "",
            received, missing, warnings, files, held,
        )
        return {"received": received, "missing": missing, "warnings": warnings}

    def _int_victron_shipment_note(self, order_number, shipment_number, shipped_via, received, missing, warnings, files, held):
        title = self.env._("Victron shipment %(shipment)s for order %(order)s.", shipment=shipment_number or "—", order=order_number or "—")
        if shipped_via:
            title = f"{title} {self.env._('Shipped via %(carrier)s.', carrier=shipped_via)}"
        received_items = Markup("").join(
            Markup("<li>%s — %s × %s%s</li>") % (
                escape(item["sku"]),
                escape(item["name"]),
                item["qty"],
                escape(self.env._(" (%s serials)", item["serials"]) if item["serials"] else ""),
            )
            for item in received
        )
        body = Markup("<p>%s</p><ul>%s</ul>") % (escape(title), received_items)
        if missing:
            missing_items = Markup("").join(
                Markup("<li>%s — %s × %s</li>") % (escape(item["sku"]), escape(item["name"]), item["qty"])
                for item in missing
            )
            body += Markup("<p>%s</p><ul>%s</ul>") % (
                escape(self.env._("These are not on this receipt, so they were not received:")),
                missing_items,
            )
        if held:
            held_items = Markup("").join(
                Markup("<li>%s — %s</li>") % (
                    escape(move.product_id.default_code or move.product_id.display_name),
                    escape(move.product_id.display_name),
                )
                for move in held
            )
            body += Markup("<p>%s</p><ul>%s</ul>") % (
                escape(self.env._(
                    "These are not in this shipment, so the quantity was set to 0. "
                    "Validate the receipt to put them on a backorder:"
                )),
                held_items,
            )
        if warnings:
            warning_items = Markup("").join(Markup("<li>%s</li>") % escape(warning) for warning in warnings)
            body += Markup("<ul>%s</ul>") % warning_items
        body += Markup("<p>%s</p>") % escape(self.env._(
            "The receipt was not validated. Lines at 0 go on a backorder when you receive it."
        ))
        attachments = self.env["ir.attachment"]
        for filename, raw, mimetype in files or []:
            if not raw:
                continue
            attachments |= self.env["ir.attachment"].create({
                "name": filename or "victron-shipment",
                "datas": base64.b64encode(raw).decode(),
                "res_model": "stock.picking",
                "res_id": self.id,
                "mimetype": mimetype,
            })
        self.message_post(body=body, attachment_ids=attachments.ids, subtype_xmlid="mail.mt_note")
