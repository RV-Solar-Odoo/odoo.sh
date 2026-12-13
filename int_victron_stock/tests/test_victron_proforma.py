import json
import os
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_victron_stock.models import victron_claude
from odoo.addons.int_victron_stock.models.victron_claude import (
    VictronReadError,
    build_body,
    content_blocks,
    order_from_document,
    packing_from_document,
    read_victron_document,
    serials_from_columns,
)
from odoo.addons.int_victron_stock.models.victron_proforma import (
    VictronProformaError,
    parse_victron_proforma,
)


FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "victron_proforma_8829674.txt")

SHORT = """
Order Nbr. 8829674
Order Date 12/02/26
Payment Terms 100 % Prepayment :
Ship Terms DDP
1 2.0 BPP900450130 Cerbo GX MK3 176.400 12/02/26 352.80 USD
2 1.0 MISSING999 Unknown widget 10.000 12/02/26 10.00 USD
TOTAL AMOUNT
362.80
"""


@tagged("post_install", "-at_install")
class TestVictronProforma(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({
            "name": "Victron Proforma Vendor",
            "supplier_rank": 1,
        })
        cls.buyer = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Victron Proforma Buyer",
            "login": "victron.proforma.buyer",
            "email": "victron.proforma.buyer@example.com",
        })
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("int_victron.vendor_partner_id", str(cls.vendor.id))
        icp.set_param("int_victron.buyer_user_id", str(cls.buyer.id))
        cls.product = cls.env["product.product"].create({
            "name": "Cerbo GX MK3",
            "type": "consu",
            "is_storable": True,
            "list_price": 400.0,
            "taxes_id": [Command.clear()],
            "default_code": "INTERNAL-CERBO",
        })
        cls.product.product_tmpl_id.victron_sku = "BPP900450130"
        cls.env["product.supplierinfo"].create({
            "partner_id": cls.vendor.id,
            "product_tmpl_id": cls.product.product_tmpl_id.id,
            "price": 60.0,
        })

    def test_real_proforma_reads_every_line_and_ignores_transport(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            parsed = parse_victron_proforma(handle.read())
        self.assertEqual(parsed["order_number"], "8829674")
        self.assertEqual(parsed["order_date"], date(2026, 12, 2))
        self.assertEqual(parsed["payment_terms"], "100 % Prepayment")
        self.assertEqual(parsed["ship_terms"], "DDP")
        self.assertEqual(len(parsed["lines"]), 81)
        self.assertAlmostEqual(parsed["total"], 80747.20, places=2)
        wrapped = parsed["lines"][23]
        self.assertEqual(wrapped["sku"], "ASS030560200")
        self.assertIn("bag of 2", wrapped["name"])
        self.assertEqual(parsed["lines"][17]["date"], date(2026, 12, 15))
        self.assertEqual(parsed["lines"][74]["date"], date(2027, 1, 5))
        self.assertEqual(parsed["lines"][-1]["sku"], "ORDER")
        self.assertEqual(parsed["lines"][-1]["price"], 65.0)

    def test_a_total_that_does_not_match_is_refused(self):
        text = """
        Order Nbr. 1
        1 1.0 ABC123 Widget 10.000 12/02/26 10.00 USD
        TOTAL AMOUNT
        99.00
        """
        with self.assertRaises(VictronProformaError):
            parse_victron_proforma(text)

    def test_proforma_becomes_a_draft_at_the_pdf_price(self):
        parsed = parse_victron_proforma(SHORT)
        po = self.env["purchase.order"]._int_create_from_victron_proforma(parsed, "8829674.pdf", b"")
        self.assertEqual(po.partner_id, self.vendor)
        self.assertEqual(po.partner_ref, "8829674")
        self.assertEqual(po.state, "draft")
        self.assertFalse(po.int_victron_rfq)
        self.assertFalse(po.int_backorder_po)
        self.assertEqual(po.user_id, self.buyer)
        self.assertEqual(len(po.order_line), 1)
        line = po.order_line
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(line.product_qty, 2.0)
        self.assertAlmostEqual(line.price_unit, 176.4, places=2)
        self.assertEqual(line.date_planned.date(), date(2026, 12, 2))
        note = "\n".join(po.message_ids.mapped("body"))
        self.assertIn("MISSING999", note)
        self.assertIn("Nothing has been sent to Victron", note)
        with self.assertRaises(UserError):
            self.env["purchase.order"]._int_create_from_victron_proforma(parsed, "again.pdf", b"")

    def test_commercial_invoice_reads_european_amounts(self):
        expected = [
            ("ASS030530250", 5.0, 13.0),
            ("ORI241280020", 1.0, 67.5),
            ("LYN060102010", 4.0, 137.0),
            ("SCC125110412", 1.0, 378.5),
            ("ASS030530310", 5.0, 15.5),
            ("BPP900451100", 5.0, 160.5),
            ("BPP900450130", 10.0, 196.0),
            ("ORDER", 1.0, 65.0),
        ]
        for name in (
            "victron_invoice_26097879_positioned.txt",
            "victron_invoice_26097879_plain.txt",
        ):
            with open(os.path.join(os.path.dirname(__file__), "fixtures", name), encoding="utf-8") as handle:
                parsed = parse_victron_proforma(handle.read())
            self.assertEqual(parsed["document"], "invoice")
            self.assertEqual(parsed["order_number"], "8829673")
            self.assertEqual(parsed["invoice_number"], "26097879")
            self.assertEqual(parsed["order_date"], date(2026, 12, 8))
            self.assertEqual(parsed["ship_terms"], "DDP")
            self.assertEqual(parsed["payment_terms"], "100 % Prepayment")
            self.assertEqual(parsed["your_order"], "LPM-Mike")
            self.assertAlmostEqual(parsed["total"], 3964.00, places=2)
            self.assertEqual(
                [(line["sku"], line["qty"], line["price"]) for line in parsed["lines"]],
                expected,
            )
            self.assertEqual(parsed["lines"][1]["name"], "Orion 24/12-80 DC-DC converter IP20")

    def test_commercial_invoice_reads_a_quantity_glued_to_the_part_number(self):
        # Older PDF readers print "5ASS030530250" and glue the date to the customer number.
        parsed = parse_victron_proforma("""
        Articlenumber
        Order 8829673 Your order nr .: LPM-Mike
        Invoice26097879
        2026-12-08122829
        DDP
        100 % Prepayment
        5ASS030530250 VE.Direct Cable 5m China 8544.42.90.90  65,00  13,000  65,00  1 USD
        10BPP900450130 Cerbo GX MK3 Malaysia 8517.18.00.50  1.960,00  196,000  1.960,00  2 USD
        Ordercosts  65,00 USD
        2.025,00
        2.090,00
        """)
        self.assertEqual(parsed["order_date"], date(2026, 12, 8))
        self.assertEqual(parsed["your_order"], "LPM-Mike")
        self.assertEqual(parsed["lines"][0]["sku"], "ASS030530250")
        self.assertEqual(parsed["lines"][0]["qty"], 5.0)
        self.assertEqual(parsed["lines"][1]["qty"], 10.0)
        self.assertAlmostEqual(parsed["total"], 2090.00, places=2)

    def test_commercial_invoice_becomes_a_draft_at_the_pdf_price(self):
        parsed = parse_victron_proforma("""
        Articlenumber
        Order 8829673 Your order nr.: LPM-Mike
        Invoice26097879
        2026-12-08
        DDP
        100 % Prepayment
        10 BPP900450130 Cerbo GX MK3 India 8517.18.00.50 1.960,00 196,000 1.960,00 1 USD
        1 MISSING999 Unknown widget India 8504.40.95-80 10,00 10,000 10,00 2 USD
        Ordercosts 65,00 USD
        1.970,00
        2.035,00
        """)
        po = self.env["purchase.order"]._int_create_from_victron_proforma(parsed, "26097879.pdf", b"")
        self.assertEqual(po.partner_ref, "8829673")
        self.assertEqual(po.state, "draft")
        self.assertEqual(len(po.order_line), 1)
        line = po.order_line
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(line.product_qty, 10.0)
        self.assertAlmostEqual(line.price_unit, 196.0, places=2)
        self.assertEqual(line.date_planned.date(), date(2026, 12, 8))
        note = "\n".join(po.message_ids.mapped("body"))
        self.assertIn("26097879", note)
        self.assertIn("LPM-Mike", note)
        self.assertIn("MISSING999", note)
        self.assertIn("Nothing has been sent to Victron", note)
        with self.assertRaises(VictronProformaError):
            parse_victron_proforma("""
            Articlenumber
            Order 8829673
            1 BPP900450130 Cerbo GX MK3 India 8517.18.00.50 10,00 10,000 10,00 1 USD
            1 MISSING999 Unknown widget India 8504.40.95-80 5,00 5,000 5,00 2 USD
            99,00
            """)

    def setUp(self):
        super().setUp()
        # No test sends a real request: the key is empty unless a test gives one.
        key = patch.object(type(self.env["purchase.order"]), "_int_victron_anthropic_key", return_value="")
        self.key = key.start()
        self.addCleanup(key.stop)
        victron_claude._CACHE.clear()

    def _reply(self, data):
        return {"stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": json.dumps(data)},
        ]}

    def _document(self, **values):
        document = {
            "document_type": "proforma",
            "order_number": "8829674",
            "invoice_number": "",
            "shipment_number": "",
            "document_date": "2026-12-02",
            "your_order": "",
            "payment_terms": "100 % Prepayment",
            "ship_terms": "DDP",
            "shipped_via": "",
            "currency": "USD",
            "total": None,
            "lines": [],
        }
        document.update(values)
        return document

    def _line(self, **values):
        line = {"nbr": None, "sku": "", "name": "", "qty": 1, "unit_price": None, "amount": None,
                "planned_date": "", "pallet": "", "serials": []}
        line.update(values)
        return line

    def test_claude_request_uses_sonnet_and_structured_json(self):
        body = build_body(content_blocks(b"%PDF-1.4", "order.pdf"), victron_claude.SYSTEM,
                          victron_claude.DOCUMENT_SCHEMA, "Read this document.")
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(body["fallbacks"], "default")
        self.assertNotIn("temperature", body)
        self.assertEqual(body["messages"][0]["content"][0]["type"], "document")
        photo = content_blocks(b"\xff\xd8\xff\xe0 photo", "slip.jpg")
        self.assertEqual(photo[0]["source"]["media_type"], "image/jpeg")
        sheet = content_blocks(b"a,b", "list.csv", sheet_text="a\tb")
        self.assertEqual(sheet[0]["type"], "text")

    def test_claude_json_fills_a_purchase_with_planned_dates(self):
        document = self._document(total=2680.8, lines=[
            self._line(nbr=1, sku="BPP 900450130", name="Cerbo GX MK3", qty=2, unit_price=176.4,
                       amount=352.8, planned_date="2026-12-15"),
            self._line(nbr=2, sku="PMP483105000", name="MultiPlus-II", qty=2, unit_price=1131.5,
                       amount=2263.0, planned_date="2027-01-05"),
            self._line(nbr=3, sku="ORDER", name="Ordercosts", qty=1, unit_price=65.0, amount=65.0),
        ])
        parsed = order_from_document(document)
        self.assertEqual(parsed["order_number"], "8829674")
        self.assertEqual(parsed["document"], "proforma")
        self.assertEqual(
            [(line["sku"], line["date"]) for line in parsed["lines"]],
            [
                ("BPP900450130", date(2026, 12, 15)),
                ("PMP483105000", date(2027, 1, 5)),
                ("ORDER", date(2026, 12, 2)),
            ],
        )
        self.assertAlmostEqual(parsed["total"], 2680.8, places=2)
        po = self.env["purchase.order"]._int_create_from_victron_proforma(parsed, "8829674.pdf", b"%PDF-1.4")
        line = po.order_line.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(line.date_planned.date(), date(2026, 12, 15))
        self.assertAlmostEqual(line.price_unit, 176.4, places=2)

    def test_claude_json_for_an_invoice_and_a_packing_list(self):
        invoice = order_from_document(self._document(
            document_type="invoice", order_number="Order 8829673", invoice_number="26097879",
            document_date="2026-12-08", your_order="LPM-Mike", total=3964.0,
            lines=[self._line(sku="ASS030530250", name="VE.Direct Cable 5m", qty=5, amount=65.0)],
        ))
        self.assertEqual(invoice["document"], "invoice")
        self.assertEqual(invoice["order_number"], "8829673")
        self.assertEqual(invoice["invoice_number"], "26097879")
        self.assertEqual(invoice["your_order"], "LPM-Mike")
        self.assertEqual(invoice["lines"][0]["price"], 13.0)
        self.assertEqual(invoice["lines"][0]["nbr"], 1)
        packing = packing_from_document(self._document(
            document_type="packing_list", order_number="8829673", shipment_number="26097879",
            shipped_via="FedEx Ground", lines=[
                self._line(sku="BPP900450130", name="Cerbo GX MK3", qty=1, serials=["hq2636c6zhz"]),
                self._line(sku="BPP900450130", name="Cerbo GX MK3", qty=1, serials=["HQ2636FUT26"]),
                self._line(sku="ASS030530250", name="VE.Direct Cable 5m", qty=5),
            ],
        ))
        by_sku = {line["sku"]: line for line in packing["lines"]}
        self.assertEqual(packing["shipment_number"], "26097879")
        self.assertEqual(by_sku["BPP900450130"]["qty"], 2.0)
        self.assertEqual(by_sku["BPP900450130"]["serials"], ["HQ2636C6ZHZ", "HQ2636FUT26"])
        self.assertEqual(by_sku["ASS030530250"]["serials"], [])
        self.assertEqual(len(packing["serials"]["by_sku"]["BPP900450130"]), 2)
        with self.assertRaises(VictronReadError):
            order_from_document(self._document(order_number="", lines=[self._line(sku="X1", qty=1)]))

    def test_claude_reads_the_upload_when_the_key_is_set(self):
        sent = []
        document = self._document(lines=[
            self._line(nbr=1, sku="BPP900450130", name="Cerbo GX MK3", qty=2, unit_price=176.4, amount=352.8),
        ])

        def fake(key, body):
            sent.append(body)
            return self._reply(document)

        self.key.return_value = "sk-victron"
        with patch.object(victron_claude, "_post", fake):
            parsed = self.env["purchase.order"]._int_read_victron_purchase_pdf(b"%PDF-1.4 new layout", "order.pdf")
            # Classifying and then reading the same file sends it once.
            self.env["purchase.order"]._int_read_victron_purchase_pdf(b"%PDF-1.4 new layout", "order.pdf")
        self.assertEqual(len(sent), 1)
        self.assertEqual(parsed["lines"][0]["sku"], "BPP900450130")
        self.assertEqual(parsed["lines"][0]["date"], date(2026, 12, 2))

    def test_an_unknown_layout_is_classified_by_claude(self):
        orders = self.env["purchase.order"]
        unknown = b"%PDF-1.4 a layout with none of the usual words"
        self.assertIsNone(orders._int_classify_victron_upload(unknown, "slip.pdf"))
        self.key.return_value = "sk-victron"
        with patch.object(victron_claude, "_post", lambda key, body: self._reply({"document_type": "packing_list"})):
            self.assertEqual(orders._int_classify_victron_upload(unknown, "slip.pdf"), "packing")
        with patch.object(victron_claude, "_post", lambda key, body: self._reply({"document_type": "other"})):
            self.assertIsNone(orders._int_classify_victron_upload(unknown, "bill.pdf"))

    def test_a_serial_spreadsheet_is_mapped_without_sending_its_keys(self):
        secret = "a" * 64
        text = (
            "Serial;Article;Portal;Code;Key\n"
            "HQ2637ZQEPU;BPP900451100;c0619abe28b0;620220865;%s\n"
            "HQ2637YZGAT;BPP900451100;c0619abe2271;991027530;%s\n" % (secret, secret)
        )
        sent = []

        def fake(key, body):
            sent.append(json.dumps(body))
            return self._reply({
                "document_type": "serial_list", "header_row": 0, "sku": 1, "serial": 0, "vrm": 2,
                "starting_code": 3, "payg_hmac": -1, "openpaygo_key": 4,
                "order_number": "8829674", "shipment_number": "",
            })

        self.key.return_value = "sk-victron"
        with patch.object(victron_claude, "_post", fake):
            serials, order_number, shipment = self.env["purchase.order"]._int_read_victron_serial_file(
                text.encode(), "shipment.csv",
            )
        self.assertNotIn(secret, sent[0])
        self.assertEqual(order_number, "8829674")
        self.assertEqual(shipment, "")
        first = serials["by_sku"]["BPP900451100"][0]
        self.assertEqual(first["serial"], "HQ2637ZQEPU")
        self.assertEqual(first["vrm"], "c0619abe28b0")
        self.assertEqual(first["starting_code"], "620220865")
        self.assertEqual(first["openpaygo_key"], secret)
        self.assertEqual(len(serials["lines"]), 2)
        with self.assertRaises(VictronReadError):
            serials_from_columns([["a", "b"]], {"sku": 0, "serial": -1})

    def test_without_a_key_the_built_in_reader_still_works(self):
        self.assertFalse(self.env["purchase.order"]._int_victron_anthropic_key())
        with self.assertRaises(VictronProformaError):
            self.env["purchase.order"]._int_read_victron_purchase_pdf(b"\xff\xd8\xff photo", "photo.jpg")
        with self.assertRaises(VictronReadError):
            read_victron_document(b"%PDF-1.4", "a.pdf", "")
