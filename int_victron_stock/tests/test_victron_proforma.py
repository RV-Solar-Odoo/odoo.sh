import json
import os
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_victron_stock.models.victron_claude import (
    VictronReadError,
    order_from_payload,
    packing_from_payload,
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

    def test_claude_json_fills_a_victron_purchase_and_a_packing_list(self):
        parsed = order_from_payload({
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps({
                "order_number": "Order 8829673",
                "invoice_number": "26097879",
                "order_date": "2026-12-08",
                "payment_terms": "100 % Prepayment",
                "ship_terms": "DDP",
                "your_order": "LPM-Mike",
                "lines": [
                    {"nbr": 1, "sku": "ASS 030530250", "name": "VE.Direct Cable 5m", "qty": 5, "price": "13,000", "amount": "65,00"},
                    {"nbr": 2, "sku": "BPP900450130", "name": "Cerbo GX MK3", "qty": 10, "price": "196,000", "amount": "1.960,00"},
                ],
            })}],
        })
        self.assertEqual(parsed["document"], "invoice")
        self.assertEqual(parsed["order_number"], "8829673")
        self.assertEqual(parsed["invoice_number"], "26097879")
        self.assertEqual(parsed["your_order"], "LPM-Mike")
        self.assertEqual(parsed["order_date"], date(2026, 12, 8))
        self.assertEqual(parsed["lines"][0]["sku"], "ASS030530250")
        self.assertEqual(parsed["lines"][0]["price"], 13.0)
        self.assertEqual(parsed["lines"][0]["amount"], 65.0)
        self.assertEqual(parsed["lines"][1]["amount"], 1960.0)
        packing = packing_from_payload({
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps({
                "order_number": "8829674/26098528",
                "shipment_number": "26098528",
                "shipped_via": "Estes",
                "lines": [{
                    "sku": "BPP900451100",
                    "name": "Cerbo GX",
                    "qty": 2,
                    "pallet": "56565",
                    "serials": ["hq1", "HQ1", "HQ2"],
                }],
            })}],
        })
        self.assertEqual(packing["order_number"], "8829674")
        self.assertEqual(packing["shipment_number"], "26098528")
        self.assertEqual(packing["lines"][0]["serials"], ["HQ1", "HQ2"])
        self.assertEqual(packing["serials"]["by_sku"]["BPP900451100"][0]["vrm"], "")
        with self.assertRaises(VictronReadError):
            order_from_payload({"stop_reason": "max_tokens", "content": []})

    def _claude(self, data):
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(data)}]}

    def _claude_order(self, lines, printed_total=0, order_date="2026-12-02"):
        return {
            "order_number": "8829674",
            "invoice_number": "",
            "order_date": order_date,
            "payment_terms": "100 % Prepayment",
            "ship_terms": "DDP",
            "your_order": "",
            "printed_total": printed_total,
            "lines": lines,
        }

    def test_claude_keeps_each_lines_planned_date(self):
        parsed = order_from_payload(self._claude(self._claude_order([
            {"nbr": 1, "sku": "BPP900450130", "name": "Cerbo GX MK3", "qty": 2,
             "price": 176.4, "amount": 352.8, "planned_date": "2026-12-15"},
            {"nbr": 2, "sku": "PMP483105000", "name": "MultiPlus-II", "qty": 2,
             "price": 1131.5, "amount": 2263.0, "planned_date": "1/5/27"},
            {"nbr": 0, "sku": "ORDER", "name": "Ordercosts", "qty": 1,
             "price": 65.0, "amount": 65.0, "planned_date": ""},
        ], printed_total=2680.8)))
        self.assertEqual(
            [(line["sku"], line["nbr"], line["date"]) for line in parsed["lines"]],
            [
                ("BPP900450130", 1, date(2026, 12, 15)),
                ("PMP483105000", 2, date(2027, 1, 5)),
                ("ORDER", 3, date(2026, 12, 2)),
            ],
        )
        self.assertAlmostEqual(parsed["total"], 2680.8, places=2)
        po = self.env["purchase.order"]._int_create_from_victron_proforma(parsed, "8829674.pdf", b"")
        self.assertEqual(po.order_line.filtered(lambda line: line.product_id == self.product).date_planned.date(), date(2026, 12, 15))

    def test_claude_json_that_does_not_add_up_is_refused(self):
        cerbo = {"sku": "BPP900450130", "name": "Cerbo GX MK3", "qty": 2,
                 "price": 176.4, "amount": 352.8, "planned_date": ""}
        with self.assertRaises(VictronReadError):
            # Line 2 is missing.
            order_from_payload(self._claude(self._claude_order([
                dict(cerbo, nbr=1), dict(cerbo, nbr=3),
            ])))
        with self.assertRaises(VictronReadError):
            # The lines do not reach the printed total.
            order_from_payload(self._claude(self._claude_order([dict(cerbo, nbr=1)], printed_total=999.0)))
        with self.assertRaises(VictronReadError):
            # Quantity times price is not the line amount.
            order_from_payload(self._claude(self._claude_order([dict(cerbo, nbr=1, amount=400.0)])))

    def test_claude_reads_the_purchase_pdf_when_the_key_is_set(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.anthropic_key", "sk-victron")
        expected = order_from_payload({
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps({
                "order_number": "8829673",
                "invoice_number": "",
                "order_date": "2026-12-08",
                "payment_terms": "",
                "ship_terms": "DDP",
                "your_order": "",
                "lines": [{
                    "nbr": 1, "sku": "BPP900450130", "name": "Cerbo GX MK3",
                    "qty": 2, "price": 176.4, "amount": 352.8,
                }],
            })}],
        })

        def fake(raw, filename, key, poster=None):
            self.assertEqual(key, "sk-victron")
            self.assertNotIn("sk-victron", raw.decode("latin1", errors="replace"))
            return expected

        with patch("odoo.addons.int_victron_stock.models.purchase_order.read_victron_order", fake):
            parsed = self.env["purchase.order"]._int_read_victron_purchase_pdf(b"%PDF-1.4", "order.pdf")
        self.assertEqual(parsed["lines"][0]["sku"], "BPP900450130")
        self.assertEqual(parsed["lines"][0]["date"], date(2026, 12, 8))
        params.set_param("ai.anthropic_key", "")
        params.set_param("int_sale.anthropic_api_key", "")
        with patch.dict("os.environ", {"ODOO_AI_ANTHROPIC_TOKEN": ""}):
            with patch("odoo.addons.int_victron_stock.models.purchase_order.read_victron_order", fake):
                with self.assertRaises(VictronProformaError):
                    self.env["purchase.order"]._int_read_victron_purchase_pdf(b"not-a-pdf", "note.pdf")
