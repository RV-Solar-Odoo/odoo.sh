import os

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

import base64
import json

from odoo.addons.int_victron_stock.models.victron_claude import VictronReadError, packing_from_payload
from odoo.addons.int_victron_stock.models.victron_receipt import (
    merge_victron_serials,
    parse_victron_packing_list,
    parse_victron_serials,
)
from odoo.addons.int_victron_stock.models.victron_upload import (
    classify_victron_file,
    order_number_in_ref,
)

PACKING = os.path.join(os.path.dirname(__file__), "fixtures", "victron_packing_list.txt")
PACKING_SERIALS = os.path.join(os.path.dirname(__file__), "fixtures", "victron_packing_list_serials.txt")

SHORT_PACKING = """
Ref. Number 8829674/26098528 Shipped Via Estes
ASS 030530250 VE.Direct Cable 5m Pallet: 62234 50.00 Each 50.00 Each 0.024 0.99
BPP900451100 Cerbo GX Pallet: 56565 2.00 Each 2.00 Each 0.032 8.40
ZZZ999999 Not on the receipt Pallet: 1 1.00 Each 1.00 Each 0.01 0.01
53.00 53.00 0.10 1.00
"""

SHORT_SERIALS = """Part number,Serial number,VRM Portal ID,PAYG-HMAC private key,OpenPAYGO private key,OpenPAYGO starting code
BPP900451100,HQ1,c061aaa,,,111
BPP900451100,HQ2,c061bbb,encrypted,encrypted,222
"""


@tagged("post_install", "-at_install")
class TestVictronReceipt(TransactionCase):

    def test_packing_list_reads_spaced_part_numbers(self):
        with open(PACKING, encoding="utf-8") as handle:
            parsed = parse_victron_packing_list(handle.read())
        self.assertEqual(parsed["order_number"], "8829674")
        self.assertEqual(parsed["shipment_number"], "26098528")
        self.assertEqual(parsed["shipped_via"], "Estes")
        self.assertEqual(
            [(line["sku"], line["qty"]) for line in parsed["lines"]],
            [
                ("ASS030530250", 50.0),
                ("ASS030530310", 25.0),
                ("BPP900451100", 20.0),
                ("BPP900453100", 5.0),
                ("CCH012050000", 3.0),
                ("LYN060404010", 10.0),
                ("PMP122305122", 3.0),
            ],
        )
        self.assertEqual(parsed["total"], 116.0)
        self.assertFalse(parsed["serials"]["lines"])

    def test_packing_list_with_serials_on_each_row(self):
        with open(PACKING_SERIALS, encoding="utf-8") as handle:
            parsed = parse_victron_packing_list(handle.read())
        self.assertEqual(parsed["order_number"], "8829673")
        self.assertEqual(parsed["shipment_number"], "26097879")
        self.assertEqual(parsed["shipped_via"], "FedEx Ground")
        self.assertEqual(parsed["total"], 31.0)
        by_sku = {line["sku"]: line for line in parsed["lines"]}
        self.assertEqual(by_sku["ASS030530250"]["qty"], 5.0)
        self.assertFalse(by_sku["ASS030530250"]["serials"])
        cerbo = by_sku["BPP900450130"]
        self.assertEqual(cerbo["name"], "Cerbo GX MK3")
        self.assertEqual(cerbo["qty"], 10.0)
        self.assertEqual(len(cerbo["serials"]), 10)
        self.assertIn("HQ2636C6ZHZ", cerbo["serials"])
        self.assertEqual(by_sku["BPP900451100"]["name"], "Cerbo GX MK2")
        self.assertEqual(len(by_sku["BPP900451100"]["serials"]), 5)
        self.assertEqual(by_sku["ORI241280020"]["serials"], ["HQ2617NV46C"])
        self.assertEqual(len(parsed["serials"]["lines"]), 21)
        csv_text = (
            "Part number,Serial number,VRM Portal ID,OpenPAYGO starting code\n"
            "BPP900450130,HQ2636C6ZHZ,c061aaa,620220865\n"
        )
        merged = merge_victron_serials(parse_victron_serials(csv_text), parsed["serials"])
        first = merged["by_sku"]["BPP900450130"][0]
        self.assertEqual(first["serial"], "HQ2636C6ZHZ")
        self.assertEqual(first["vrm"], "c061aaa")
        self.assertEqual(first["starting_code"], "620220865")
        self.assertEqual(len(merged["by_sku"]["BPP900450130"]), 10)

    def test_packing_list_still_reads_when_the_order_number_is_on_its_own_line(self):
        # Some PDF readers print the header labels first and the values later.
        text = """
Packing Slip
Order #
Order Date
Ref. Number
8829673
12/8/26
8829673/26097879
FedEx Ground
ASS030530250 VE.Direct Cable 5m 1 Each 1.00
BPP900450130 Cerbo GX MK3 HQ2636C6ZHZ 1 Each .45
2 1.45
"""
        parsed = parse_victron_packing_list(text)
        self.assertEqual(parsed["order_number"], "8829673")
        self.assertEqual(parsed["shipment_number"], "26097879")
        self.assertEqual(parsed["total"], 2.0)
        by_sku = {line["sku"]: line for line in parsed["lines"]}
        self.assertEqual(by_sku["BPP900450130"]["serials"], ["HQ2636C6ZHZ"])
        parsed = parse_victron_packing_list(text + "\n1153971 7\n")
        self.assertEqual(parsed["total"], 2.0)

    def test_serial_file_keeps_vrm_and_drops_encrypted_keys(self):
        parsed = parse_victron_serials(SHORT_SERIALS)
        self.assertEqual(list(parsed["by_sku"]), ["BPP900451100"])
        first, second = parsed["lines"]
        self.assertEqual(first["vrm"], "c061aaa")
        self.assertEqual(first["starting_code"], "111")
        self.assertEqual(second["openpaygo_key"], "")
        self.assertEqual(second["payg_hmac"], "")
        self.assertEqual(second["starting_code"], "222")

    def _product(self, name, sku, tracking="none"):
        product = self.env["product.product"].create({
            "name": name,
            "type": "consu",
            "is_storable": True,
            "list_price": 10.0,
            "taxes_id": [Command.clear()],
            "default_code": sku,
        })
        if tracking != "none":
            product.product_tmpl_id.tracking = tracking
        return product

    def _receipt(self, lines, partner_ref):
        vendor = self.env["res.partner"].create({"name": "Victron Receipt Vendor", "supplier_rank": 1})
        order = self.env["purchase.order"].create({
            "partner_id": vendor.id,
            "partner_ref": partner_ref,
            "order_line": [
                Command.create({
                    "product_id": product.id,
                    "product_qty": qty,
                    "price_unit": 1.0,
                    "product_uom_id": product.uom_id.id,
                })
                for product, qty in lines
            ],
        })
        order.button_confirm()
        receipt = order.picking_ids[:1]
        self.assertEqual(receipt.picking_type_code, "incoming")
        return receipt

    def test_shipment_fills_the_receipt_and_stores_serials(self):
        cable = self._product("VE.Direct Cable 5m", "ASS030530250")
        cerbo = self._product("Cerbo GX", "BPP900451100", tracking="serial")
        later = self._product("Ships later", "LATER-1")
        receipt = self._receipt([(cable, 50), (cerbo, 2), (later, 4)], "8829674")
        packing = parse_victron_packing_list(SHORT_PACKING)
        serials = parse_victron_serials(SHORT_SERIALS)
        receipt._int_apply_victron_shipment(packing, serials, [])
        cable_move = receipt.move_ids.filtered(lambda move: move.product_id == cable)
        cerbo_move = receipt.move_ids.filtered(lambda move: move.product_id == cerbo)
        later_move = receipt.move_ids.filtered(lambda move: move.product_id == later)
        self.assertTrue(cable_move.picked)
        self.assertEqual(cable_move.quantity, 50.0)
        self.assertTrue(cerbo_move.picked)
        self.assertEqual(len(cerbo_move.move_line_ids), 2)
        lots = cerbo_move.move_line_ids.lot_id.sorted("name")
        self.assertEqual(lots.mapped("name"), ["HQ1", "HQ2"])
        self.assertEqual(lots[0].int_vrm_portal_id, "c061aaa")
        self.assertEqual(lots[0].int_openpaygo_starting_code, "111")
        self.assertFalse(lots[1].int_openpaygo_private_key)
        self.assertTrue(later_move.picked)
        self.assertEqual(later_move.quantity, 0.0)
        note = "\n".join(receipt.message_ids.mapped("body"))
        self.assertIn("ZZZ999999", note)
        self.assertIn("was not validated", note)
        self.assertIn("LATER-1", note)
        self.assertIn("set to 0", note)
        self.assertTrue(receipt.int_victron_shipment_started)

    def test_later_uploads_add_and_leave_zeros_alone(self):
        cable = self._product("VE.Direct Cable 5m", "ASS030530250")
        cerbo = self._product("Cerbo GX", "BPP900451100", tracking="serial")
        lynx = self._product("Lynx", "LYN060404010")
        receipt = self._receipt([(cable, 50), (cerbo, 2), (lynx, 10)], "8829674")
        receipt._int_apply_victron_shipment(
            parse_victron_packing_list(SHORT_PACKING), {"lines": [], "by_sku": {}}, [],
        )
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == cable).quantity, 50.0)
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == cerbo).quantity, 2.0)
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == lynx).quantity, 0.0)
        more = parse_victron_packing_list("""
Ref. Number 8829674/26099999 Shipped Via Estes
ASS 030530250 VE.Direct Cable 5m Pallet: 1 10.00 Each 10.00 Each 0.01 0.20
LYN060404010 Lynx Pallet: 1 4.00 Each 4.00 Each 0.01 0.40
14.00 14.00 0.02 0.60
""")
        receipt._int_apply_victron_shipment(more, {"lines": [], "by_sku": {}}, [])
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == cable).quantity, 60.0)
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == cerbo).quantity, 2.0)
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == lynx).quantity, 4.0)
        extra = parse_victron_serials("Part number,Serial number\nBPP900451100,HQ3\n")
        receipt._int_apply_victron_shipment(
            {"order_number": "8829674", "lines": [], "shipment_number": "2", "serials": {"lines": [], "by_sku": {}}},
            extra,
            [],
        )
        cerbo_move = receipt.move_ids.filtered(lambda move: move.product_id == cerbo)
        self.assertEqual(cerbo_move.move_line_ids.lot_id.mapped("name"), ["HQ3"])
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == lynx).quantity, 4.0)
        note = "\n".join(receipt.message_ids.mapped("body"))
        self.assertIn("Added to the quantities", note)

    def test_a_serial_file_for_other_products_does_not_clear_the_packing_list(self):
        cable = self._product("VE.Direct Cable 5m", "ASS030530250")
        cerbo = self._product("Cerbo GX", "BPP900451100", tracking="serial")
        lynx = self._product("Lynx", "LYN060404010", tracking="serial")
        receipt = self._receipt([(cable, 50), (cerbo, 2), (lynx, 1)], "8829674")
        packing = parse_victron_packing_list(SHORT_PACKING)
        serials = parse_victron_serials(
            "Part number,Serial number\nLYN060404010,HQ9\n"
        )
        receipt._int_apply_victron_shipment(packing, serials, [])
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == cable).quantity, 50.0)
        cerbo_move = receipt.move_ids.filtered(lambda move: move.product_id == cerbo)
        self.assertEqual(cerbo_move.quantity, 2.0)
        self.assertFalse(cerbo_move.move_line_ids.lot_id)
        lynx_move = receipt.move_ids.filtered(lambda move: move.product_id == lynx)
        self.assertEqual(lynx_move.move_line_ids.lot_id.name, "HQ9")

    def test_upload_finds_the_receipt_for_that_order_number(self):
        self.assertTrue(order_number_in_ref("8829674", "8829674"))
        self.assertFalse(order_number_in_ref("8829674", "882967"))
        self.assertEqual(classify_victron_file(SHORT_SERIALS.encode(), "serials_8829674_26098528.csv"), "serials")
        self.assertIsNone(classify_victron_file(b"not a victron file", "note.txt"))
        cable = self._product("Listed cable", "ASS030530250")
        receipt = self._receipt([(cable, 5)], "8829673")
        self.env["ir.config_parameter"].sudo().set_param(
            "int_victron.vendor_partner_id", str(receipt.partner_id.id),
        )
        found = self.env["purchase.order"]._int_receipt_for_victron_order("8829673")
        self.assertEqual(found, receipt)
        with self.assertRaises(UserError):
            self.env["purchase.order"]._int_receipt_for_victron_order("882967")

    def test_a_different_order_number_is_refused(self):
        cable = self._product("Other cable", "ASS030530250")
        receipt = self._receipt([(cable, 50)], "9999999")
        packing = parse_victron_packing_list(SHORT_PACKING)
        with self.assertRaises(UserError):
            receipt._int_apply_victron_shipment(packing, {"by_sku": {}}, [])
        self.assertFalse(receipt.move_ids.picked)

    def test_a_corrected_part_number_receives_onto_the_purchase_product(self):
        mk2 = self._product("Cerbo GX MK2", "BPP900450110", tracking="serial")
        later = self._product("Ships later", "LATER-1")
        receipt = self._receipt([(mk2, 20), (later, 1)], "8829674")
        packing = parse_victron_packing_list("""
Ref. Number 8829674/26098528 Shipped Via Estes
BPP900451100 Cerbo GX Pallet: 56565 20.00 Each 20.00 Each 0.032 8.40
20.00 20.00 0.03 8.40
""")
        wizard = self.env["int.victron.receipt.wizard"].create({
            "picking_id": receipt.id,
            "line_ids": [Command.create({
                "file_sku": "BPP900451100",
                "sku": "BPP900450110",
                "name": "Cerbo GX",
                "quantity": 20,
            })],
        })
        self.assertEqual(wizard._int_line_products()["BPP900451100"], mk2)
        wizard.line_ids.write({"sku": "BPP900451100", "product_id": mk2.id})
        self.assertEqual(wizard._int_line_products()["BPP900451100"], mk2)
        with self.assertRaises(UserError):
            receipt._int_apply_victron_shipment(packing, {"by_sku": {}}, [])
        receipt._int_apply_victron_shipment(
            packing, {"by_sku": {}}, [], products=wizard._int_line_products(),
        )
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == mk2).quantity, 20.0)
        self.assertEqual(receipt.move_ids.filtered(lambda move: move.product_id == later).quantity, 0.0)
        self.assertIn("BPP900450110", "\n".join(receipt.message_ids.mapped("body")))

    def _claude_packing(self, lines, printed_total=0):
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps({
            "order_number": "8829673",
            "shipment_number": "26097879",
            "shipped_via": "FedEx Ground",
            "printed_total": printed_total,
            "lines": lines,
        })}]}

    def test_claude_rows_for_one_part_number_add_up(self):
        row = {"sku": "BPP900450130", "name": "Cerbo GX MK3", "qty": 1, "pallet": ""}
        parsed = packing_from_payload(self._claude_packing([
            {"sku": "ASS030530250", "name": "VE.Direct Cable 5m", "qty": 5, "pallet": "", "serials": []},
            dict(row, serials=["HQ2636C6ZHZ"]),
            dict(row, serials=["HQ2636FUT26"]),
        ], printed_total=7))
        by_sku = {line["sku"]: line for line in parsed["lines"]}
        self.assertEqual(by_sku["BPP900450130"]["qty"], 2.0)
        self.assertEqual(by_sku["BPP900450130"]["serials"], ["HQ2636C6ZHZ", "HQ2636FUT26"])
        self.assertEqual(len(parsed["serials"]["by_sku"]["BPP900450130"]), 2)
        self.assertEqual(parsed["total"], 7.0)
        with self.assertRaises(VictronReadError):
            packing_from_payload(self._claude_packing([dict(row, serials=[])], printed_total=31))
        with self.assertRaises(VictronReadError):
            packing_from_payload(self._claude_packing([dict(row, serials=["HQ1", "HQ2"])]))

    def test_a_shipment_already_received_is_flagged(self):
        cable = self._product("VE.Direct Cable 5m", "ASS030530250")
        cerbo = self._product("Cerbo GX", "BPP900451100", tracking="serial")
        first = self._receipt([(cable, 50), (cerbo, 2)], "8829674")
        first._int_apply_victron_shipment(
            parse_victron_packing_list(SHORT_PACKING), parse_victron_serials(SHORT_SERIALS), [],
        )
        first.button_validate()
        self.assertEqual(first.state, "done")
        second = self._receipt([(cerbo, 2)], "8829675")
        wizard = self.env["int.victron.receipt.wizard"].create({
            "picking_id": second.id,
            "serial_file": base64.b64encode(SHORT_SERIALS.encode()),
            "serial_filename": "serials_8829675_26098529.csv",
        })
        wizard.action_read()
        self.assertIn("2 of the 2 serial numbers", wizard.received_note)
        self.assertIn(first.name, wizard.received_note)
        fresh = self.env["int.victron.receipt.wizard"].create({
            "picking_id": second.id,
            "serial_file": base64.b64encode(SHORT_SERIALS.replace("HQ1", "HQ9").replace("HQ2", "HQ8").encode()),
            "serial_filename": "serials_8829675_26098529.csv",
        })
        fresh.action_read()
        self.assertFalse(fresh.received_note)
