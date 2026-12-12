import os
from datetime import date

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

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
