import base64
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_sale_customizations.models.po_claude import (
    PoReadError,
    build_body,
    file_blocks,
    parse_purchase_order,
)


@tagged("post_install", "-at_install")
class TestPortalOrders(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.product = cls.env["product.product"].create({
            "name": "Portal order service",
            "type": "service",
            "list_price": 15,
            "sale_ok": True,
            "default_code": "INT-PORTAL-SVC",
        })
        if "is_published" in cls.product.product_tmpl_id._fields:
            cls.product.product_tmpl_id.is_published = True

    def _order(self, partner, name_ref="PO-1"):
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "client_order_ref": name_ref,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1,
            })],
        })
        order.action_confirm()
        return order

    def _portal(self, partner, login, role):
        partner.sudo().write({"int_portal_role": role})
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "name": partner.name,
            "login": login,
            "email": login,
            "partner_id": partner.id,
            "company_id": self.company.id,
            "company_ids": [Command.set([self.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])],
        })

    def test_search_domain_uses_order_date_and_each_field(self):
        dealer = self.env["res.partner"].create({"name": "Search Dealer", "is_company": True})
        order = self._order(dealer, "PO-SEARCH")
        SaleOrder = self.env["sale.order"]
        by_name = SaleOrder._int_portal_order_domain(dealer, search=order.name, search_in="name")
        self.assertIn(order, SaleOrder.search(by_name))
        by_po = SaleOrder._int_portal_order_domain(dealer, search="PO-SEARCH", search_in="po")
        self.assertIn(order, SaleOrder.search(by_po))
        by_sku = SaleOrder._int_portal_order_domain(dealer, search="INT-PORTAL-SVC", search_in="product")
        self.assertIn(order, SaleOrder.search(by_sku))
        dated = SaleOrder._int_portal_order_domain(dealer, date_begin="2000-01-01", date_end="2000-01-02")
        self.assertNotIn(order, SaleOrder.search(dated))

    def test_serial_search_stays_inside_the_dealer(self):
        dealer = self.env["res.partner"].create({"name": "Serial Dealer", "is_company": True})
        other = self.env["res.partner"].create({"name": "Other Dealer", "is_company": True})
        buyer = self._portal(dealer, "serial-buyer@example.com", "buyer")
        SaleOrder = self.env["sale.order"]
        self.assertEqual(SaleOrder.with_user(buyer)._int_serial_order_ids(other, "SECRET-LOT"), [])

    def test_po_rows_and_unknown_sku(self):
        rows = [
            ["PO Number", "PO-9"],
            [],
            ["SKU", "Qty"],
            ["INT-PORTAL-SVC", 2],
            ["MISSING", "nope"],
            ["", 1],
        ]
        po_number, parsed = self.env["sale.order"]._int_po_rows(rows)
        self.assertEqual(po_number, "PO-9")
        self.assertEqual(parsed[0], ("INT-PORTAL-SVC", 2))
        added, rejected = self.env["sale.order"]._int_match_po_rows(parsed, False)
        self.assertTrue(added)
        self.assertEqual(added[0][0].default_code, "INT-PORTAL-SVC")
        self.assertEqual(len(rejected), 2)

    def test_po_upload_reads_common_columns_and_text(self):
        SaleOrder = self.env["sale.order"]
        rows = [
            ["P.O. #", "PO-77"],
            [],
            ["Part Number", "Qty Ordered"],
            ["int-portal-svc", "2 pcs"],
            ["INT-PORTAL-SVC", "nope"],
        ]
        po_number, parsed = SaleOrder._int_po_rows(rows)
        self.assertEqual(po_number, "PO-77")
        self.assertEqual(parsed[0], ("int-portal-svc", "2 pcs"))
        added, rejected = SaleOrder._int_match_po_rows(parsed, False)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0][1], 2)
        self.assertEqual(len(rejected), 1)
        self.product.barcode = "BC-PORTAL-1"
        barcode_po, barcode_rows = SaleOrder._int_po_rows([
            ["UPC", "Quantity"],
            ["bc portal 1", 1],
        ])
        added, rejected = SaleOrder._int_match_po_rows(barcode_rows, False)
        self.assertFalse(barcode_po)
        self.assertEqual(added[0][0], self.product)
        self.assertFalse(rejected)
        dashed = self.env["product.product"].create({
            "name": "Dashed portal product",
            "type": "service",
            "list_price": 5,
            "sale_ok": True,
            "default_code": "ABC-123",
        })
        if "is_published" in dashed.product_tmpl_id._fields:
            dashed.product_tmpl_id.is_published = True
        added, rejected = SaleOrder._int_match_po_rows([("ABC123", 3)], False)
        self.assertEqual(added[0][0], dashed)
        self.assertFalse(rejected)
        twin = dashed.copy({"default_code": "DUP-1"})
        dashed.default_code = "DUP-1"
        if "is_published" in twin.product_tmpl_id._fields:
            twin.product_tmpl_id.is_published = True
        added, rejected = SaleOrder._int_match_po_rows([("DUP-1", 1)], False)
        self.assertFalse(added)
        self.assertIn("More than one", rejected[0][1])
        text_po, text_lines = SaleOrder._int_po_review_from_text(
            "PO Number: PO-44\nINT-PORTAL-SVC 4\nNO-SUCH-99 1\n",
            False,
        )
        self.assertEqual(text_po, "PO-44")
        matched = [line for line in text_lines if line["product_id"]]
        self.assertEqual(matched[0]["qty"], 4)
        self.assertTrue(any(line["sku"] == "NO-SUCH-99" and line["reason"] for line in text_lines))
        with self.assertRaises(UserError):
            SaleOrder._int_po_rows([["SKU", "Qty"]] + [["X", 1]] * 501)
        orders = str(self.env.ref("sale.portal_my_orders").get_combined_arch())
        self.assertIn("PO #", orders)
        review = self.env.ref("int_sale_customizations.portal_po_review").arch
        self.assertIn("/my/po-upload/confirm", review)
        self.assertIn("/my/po-upload/file", review)
        self.assertIn("/my/po-upload/lines", review)
        self.assertIn("fa-trash-o", review)
        self.assertIn("js-int-po-search", review)

    def test_po_review_can_drop_and_add_a_line(self):
        SaleOrder = self.env["sale.order"]
        lines = SaleOrder._int_po_review_lines([("INT-PORTAL-SVC", 2)], False)
        kept, error = SaleOrder._int_po_edit_review(lines, {"remove_0": "1"}, False)
        self.assertFalse(error)
        self.assertFalse(kept)
        other = self.env["product.product"].create({
            "name": "Portal add-on",
            "type": "service",
            "list_price": 9,
            "sale_ok": True,
            "default_code": "INT-PORTAL-ADD",
        })
        if "is_published" in other.product_tmpl_id._fields:
            other.product_tmpl_id.is_published = True
        kept, error = SaleOrder._int_po_edit_review(lines, {
            "include_0": "on",
            "qty_0": "2",
            "add_product": "1",
            "product_id": str(other.id),
        }, False)
        self.assertFalse(error)
        self.assertEqual([line["product_id"] for line in kept], [self.product.id, other.id])
        self.assertEqual(kept[1]["qty"], 1)
        self.assertTrue(kept[1]["include"])
        again, error = SaleOrder._int_po_edit_review(kept, {
            "include_0": "on",
            "qty_0": "2",
            "include_1": "on",
            "qty_1": "1",
            "add_product": "1",
            "product_id": str(self.product.id),
        }, False)
        self.assertFalse(error)
        self.assertEqual(len(again), 2)
        self.assertEqual(again[0]["qty"], 3)
        same, error = SaleOrder._int_po_edit_review(lines, {
            "remove_0": "1",
            "add_product": "1",
            "product_id": str(other.id),
        }, False)
        self.assertEqual(len(same), 1)
        self.assertEqual(same[0]["sku"], "INT-PORTAL-ADD")
        unchanged, error = SaleOrder._int_po_edit_review(
            lines, {"add_product": "1", "product_id": "0"}, False,
        )
        self.assertTrue(error)
        self.assertEqual(len(unchanged), 1)
        found = SaleOrder._int_po_find_products(False, "portal order")
        self.assertTrue(found)
        self.assertEqual(set(found[0]), {"id", "name", "sku", "image"})
        hidden = self.env["product.product"].create({
            "name": "Hidden portal product",
            "type": "service",
            "list_price": 5,
            "sale_ok": True,
            "default_code": "INT-PORTAL-HIDDEN",
        })
        if "is_published" in hidden.product_tmpl_id._fields:
            hidden.product_tmpl_id.is_published = False
        self.assertFalse(SaleOrder._int_po_find_products(False, "INT-PORTAL-HIDDEN"))
        import io
        import xlsxwriter
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        sheet = workbook.add_worksheet()
        sheet.write(0, 0, "SKU")
        sheet.write(0, 1, "Qty")
        sheet.write(1, 0, "INT-PORTAL-SVC")
        sheet.write(1, 1, 2)
        workbook.close()
        preview = SaleOrder._int_po_sheet_preview(buffer.getvalue())
        self.assertEqual(preview[0][0], "SKU")
        self.assertEqual(preview[1][0], "INT-PORTAL-SVC")
        text = SaleOrder._int_po_text_preview(b"SKU,Qty\nINT-PORTAL-SVC,2\n")
        self.assertIn("INT-PORTAL-SVC", text)

    def test_po_upload_reads_real_purchase_order_layouts(self):
        SaleOrder = self.env["sale.order"]
        po_number, rows = SaleOrder._int_po_rows([
            ["Purchase Order", "4500018392", "Document Date", "11/26/2026"],
            [],
            ["Item", "Material", "Short Text", "Order Quantity", "Un", "Net Price"],
            ["10", "INT-PORTAL-SVC", "Portal order service", 4, "EA", 15],
            ["20", "NO-SUCH", "Missing", 1, "EA", 1],
        ])
        self.assertEqual(po_number, "4500018392")
        added, rejected = SaleOrder._int_match_po_rows(rows, False)
        self.assertEqual(added[0][0].default_code, "INT-PORTAL-SVC")
        self.assertEqual(added[0][1], 4)
        self.assertEqual(len(rejected), 1)

        po_number, rows = SaleOrder._int_po_rows([
            ["PURCHASE ORDER"],
            ["High Country RV"],
            ["DATE", "PO #"],
            ["11/26/2026", "PO-88421"],
            [],
            ["ITEM #", "DESCRIPTION", "QTY", "UNIT PRICE", "TOTAL"],
            ["INT-PORTAL-SVC", "Portal order service", 2, 15, 30],
            ["SUBTOTAL", "", "", "", 30],
        ])
        self.assertEqual(po_number, "PO-88421")
        added, rejected = SaleOrder._int_match_po_rows(rows, False)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0][1], 2)
        self.assertFalse(rejected)

        po_number, rows = SaleOrder._int_po_rows([
            ["po-number", "line-number", "source-part-num", "description", "quantity", "uom", "price"],
            ["PO-61094", "1", "INT-PORTAL-SVC", "Service", "3", "EA", "15"],
        ])
        self.assertEqual(po_number, "PO-61094")
        added, rejected = SaleOrder._int_match_po_rows(rows, False)
        self.assertEqual(added[0][1], 3)

        po_number, rows = SaleOrder._int_po_rows([
            ["Item Code", "Description", "Quantity", "Unit Price", "Disc %", "Amount"],
            ["INT-PORTAL-SVC", "Portal order service", 2, 15, "0%", 30],
        ])
        self.assertFalse(po_number)
        added, rejected = SaleOrder._int_match_po_rows(rows, False)
        self.assertEqual(added[0][1], 2)
        self.assertFalse(rejected)
        added, rejected = SaleOrder._int_match_po_rows([
            ("Services : Portal : INT-PORTAL-SVC", 5),
        ], False)
        self.assertEqual(added[0][0].default_code, "INT-PORTAL-SVC")
        self.assertEqual(added[0][1], 5)
        self.assertFalse(rejected)

        po_number, rows = SaleOrder._int_po_rows([
            ["PO Number", "Line", "Qty Ord", "UOM", "Manufacturer Part Number", "Description"],
            ["PO-WH-441", "1", "6", "EA", "int-portal-svc", "Service"],
        ])
        self.assertEqual(po_number, "PO-WH-441")
        added, rejected = SaleOrder._int_match_po_rows(rows, False)
        self.assertEqual(added[0][1], 6)

        text_po, lines = SaleOrder._int_po_review_from_text("\n".join([
            "PURCHASE ORDER",
            "PO Box 500",
            "P.O. No. 2026-114",
            "Product/Service SKU Description Qty Rate Amount",
            "MultiPlus-II 48/3000/35-50 120V (UL 1741) INT-PORTAL-SVC Portal order service 4 1,249.00 4,996.00",
            "Subtotal 4,996.00",
        ]), False)
        self.assertEqual(text_po, "2026-114")
        matched = [line for line in lines if line["product_id"]]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["qty"], 4)
        self.assertFalse(any(line["sku"] == "120V" for line in lines))
        wrapped_po, wrapped = SaleOrder._int_po_review_from_text("\n".join([
            "P.O. No. QB-33018",
            "MultiPlus-II 48/3000/35-50 120V (UL",
            "1741)",
            "INT-PORTAL-SVC Portal order service 4 1,249.00",
        ]), False)
        self.assertEqual(wrapped_po, "QB-33018")
        self.assertEqual([line["qty"] for line in wrapped if line["product_id"]], [4])
        self.assertFalse(any(line["sku"] == "120V" for line in wrapped))
        joined = self.env["sale.order"]._int_po_join_rows([
            (40, 100, "P.O. NO."),
            (400, 99, "QB-33018"),
            (40, 80, "INT-PORTAL-SVC"),
            (300, 80, "4"),
            (360, 80, "1,249.00"),
            (40, 60, "12/4k/160-50"),
        ])
        joined_po, joined_lines = SaleOrder._int_po_review_from_text(joined, False)
        self.assertEqual(joined_po, "QB-33018")
        matched = [line for line in joined_lines if line["product_id"]]
        self.assertEqual(matched[0]["qty"], 4)
        self.assertFalse(any(line["sku"] in ("QB-33018", "12/4k/160-50") for line in joined_lines))
        bare_po, bare_lines = SaleOrder._int_po_review_from_text(
            "No. PO-5005\nINT-PORTAL-SVC 1 15.00\n",
            False,
        )
        self.assertEqual(bare_po, "PO-5005")
        self.assertEqual([line["qty"] for line in bare_lines if line["product_id"]], [1])

    def test_an_order_pdf_reads_the_units_quantity(self):
        named = self.env["product.product"].create({
            "name": "Orion XS 1400 charger",
            "type": "service",
            "list_price": 10,
            "sale_ok": True,
            "default_code": "ORI-TEST-1400",
        })
        wrapped = self.env["product.product"].create({
            "name": "Multi 48/6000/100-450/100",
            "type": "service",
            "list_price": 10,
            "sale_ok": True,
            "default_code": "INT-WRAP-1",
        })
        for product in (named, wrapped):
            if "is_published" in product.product_tmpl_id._fields:
                product.product_tmpl_id.is_published = True
        text = "\n".join([
            "Order # S00691",
            "Description Quantity Unit Price Disc.% Taxes Amount",
            "[INT-PORTAL-SVC] Portal order service 2.00 Units 15.00 0.00 Sales Tax $ 30.00",
            "[ORI-TEST-1400] Orion XS 1400 charger 2.00 Units 419.00 32.00 Sales Tax $ 569.84",
            "[INT-WRAP-1] Multi 48/6000/100-450/100",
            "Backorder",
            "1.00 Units 2,474.00 32.00 Sales Tax $ 1,682.32",
            "UPS Ground",
            "Free Shipping",
            "1.00 Units 0.00 $ 0.00",
            "Payment is due on the 10th of the month after the invoice date.",
        ])
        po_number, lines = self.env["sale.order"]._int_po_review_from_text(text, False)
        self.assertFalse(po_number)
        by_sku = {line["sku"]: line for line in lines}
        self.assertEqual(set(by_sku), {"INT-PORTAL-SVC", "ORI-TEST-1400", "INT-WRAP-1"})
        self.assertEqual(by_sku["INT-PORTAL-SVC"]["qty"], 2)
        self.assertEqual(by_sku["ORI-TEST-1400"]["qty"], 2)
        self.assertEqual(by_sku["INT-WRAP-1"]["qty"], 1)
        self.assertFalse(any(line["reason"] for line in lines))

    def test_uploaded_po_file_stays_on_the_order(self):
        partner = self.env["res.partner"].create({"name": "PO File Dealer", "is_company": True})
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1,
            })],
        })
        attachment = self.env["ir.attachment"].create({
            "name": "dealer-po.pdf",
            "datas": base64.b64encode(b"%PDF-1.4"),
            "type": "binary",
        })
        order._int_po_keep_file(attachment)
        self.assertEqual(order.int_po_attachment_id, attachment)
        self.assertEqual(attachment.res_model, "sale.order")
        self.assertEqual(attachment.res_id, order.id)
        self.assertFalse(attachment.public)
        self.assertIn(attachment, order.message_ids.attachment_ids)
        order._int_po_keep_file(attachment)
        linked = order.message_ids.filtered(lambda message: attachment in message.attachment_ids)
        self.assertEqual(len(linked), 1)
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertEqual(attachment.res_id, order.id)
        self.assertEqual(order._int_po_portal_file(), "dealer-po.pdf")

    def test_cancel_request_does_not_cancel_and_confirm_is_once(self):
        partner = self.env["res.partner"].create({"name": "Cancel Dealer", "is_company": True})
        user = self._portal(partner, "cancel-owner@example.com", "owner")
        order = self._order(partner, "CANCEL-1")
        order.int_portal_request_cancel(user, "delay", "please", "")
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.int_cancel_state, "requested")
        order.int_confirm_cancellation(self.env.user, "store_credit", "ok")
        self.assertEqual(order.state, "cancel")
        self.assertTrue(order.int_cancel_settled)
        with self.assertRaises(UserError):
            order.int_confirm_cancellation(self.env.user, "original", "again")

    def test_deny_needs_a_note_and_can_be_requested_again(self):
        partner = self.env["res.partner"].create({"name": "Deny Dealer", "is_company": True})
        user = self._portal(partner, "deny-owner@example.com", "owner")
        order = self._order(partner, "DENY-1")
        order.int_portal_request_cancel(user, "other", "", "")
        with self.assertRaises(UserError):
            order.int_deny_cancellation(self.env.user, "  ")
        order.int_deny_cancellation(self.env.user, "Keep it")
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.int_cancel_state, "denied")
        order.int_portal_request_cancel(user, "delay", "", "")
        self.assertEqual(order.int_cancel_state, "requested")

    def test_export_buttons_do_nothing_without_orders(self):
        arch = self.env.ref("sale.portal_my_orders").get_combined_arch()
        self.assertIn("No orders to export", arch)
        # The page compiles: every t-else still follows its t-if.
        self.env["ir.qweb"]._compile("sale.portal_my_orders")
        home = self.env.ref("portal.portal_my_home").get_combined_arch()
        self.assertIn("/int_sale_customizations/static/src/img/portal-upload.svg", home)
        self.assertIn("/int_contacts_customizations/static/src/img/portal-users.svg", home)

    def test_export_header_includes_the_address_columns(self):
        header = self.env["sale.order"]._int_export_header()
        for column in ("Order #", "Serial #s", "Dock", "Forklift", "Commercial/Residential", "Delivery method"):
            self.assertIn(column, header)

    def test_export_rows_are_products_only_with_the_delivery_method(self):
        goods = self.env["product.product"].create({
            "name": "Export battery", "type": "consu", "list_price": 100, "default_code": "INT-EXP-BAT",
        })
        shipping = self.env["product.product"].create({"name": "Export shipping", "type": "service", "list_price": 0})
        discount = self.env["product.product"].create({"name": "Export discount", "type": "service", "list_price": -10})
        carrier = self.env["delivery.carrier"].create({
            "name": "Export Ground", "delivery_type": "fixed", "fixed_price": 12, "product_id": shipping.id,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Export Dealer"}).id,
            "carrier_id": carrier.id,
            "order_line": [
                Command.create({"product_id": goods.id, "product_uom_qty": 2}),
                Command.create({"product_id": shipping.id, "name": "Export Ground", "price_unit": 12, "is_delivery": True}),
                Command.create({"product_id": discount.id, "price_unit": -10}),
                Command.create({"display_type": "line_note", "name": "Leave at the dock"}),
            ],
        })
        header = order._int_export_header()
        rows = order._int_export_rows()
        self.assertEqual([row[header.index("SKU")] for row in rows], ["INT-EXP-BAT"])
        self.assertEqual(rows[0][header.index("Delivery method")], "Export Ground")
        self.assertEqual(len(rows[0]), len(header))
        addable, skipped = order._int_reorder_plan(self.env["website"].search([], limit=1))
        self.assertNotIn("Export shipping", [line.product_id.name for line in addable])
        self.assertNotIn("Export shipping", [name for name, _reason in skipped])

    def test_buyer_cannot_read_invoices(self):
        dealer = self.env["res.partner"].create({"name": "Invoice Dealer", "is_company": True})
        buyer = self._portal(
            self.env["res.partner"].create({
                "name": "Invoice Buyer",
                "parent_id": dealer.id,
                "email": "invoice-buyer@example.com",
            }),
            "invoice-buyer@example.com",
            "buyer",
        )
        owner = self._portal(dealer, "invoice-owner@example.com", "owner")
        income = self.env["account.account"].search([
            ("account_type", "=", "income"),
            ("company_ids", "in", self.company.id),
        ], limit=1)
        self.assertTrue(income)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": dealer.id,
            "invoice_line_ids": [Command.create({
                "name": "Hidden from buyer",
                "quantity": 1,
                "price_unit": 10,
                "account_id": income.id,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        buyer_invoices = self.env["account.move"].with_user(buyer).search([("id", "=", invoice.id)])
        owner_invoices = self.env["account.move"].with_user(owner).search([("id", "=", invoice.id)])
        self.assertFalse(buyer_invoices)
        self.assertIn(invoice, owner_invoices)

    def test_order_page_actions_stay_on_the_html_portal(self):
        arch = self.env.ref("sale.sale_order_portal_content").get_combined_arch()
        self.assertIn("report_type != 'pdf'", arch)
        self.assertNotIn('t-if="not report_type"', arch)
        self.assertIn('t-set="order" t-value="sale_order"', arch)
        self.assertIn('id="int_cancel_modal"', arch)
        self.assertIn('data-bs-toggle="modal"', arch)
        self.assertIn("Request cancellation", arch)

    def test_claude_reply_is_po_json_for_sonnet(self):
        body = build_body(file_blocks(b"%PDF-1.4", "order.pdf"))
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["fallbacks"], "default")
        self.assertNotIn("temperature", body)
        self.assertEqual(body["messages"][0]["content"][0]["type"], "document")
        self.assertEqual(body["messages"][0]["content"][-1]["type"], "text")
        photo = file_blocks(b"\xff\xd8\xff", "photo.JPG")
        self.assertEqual(photo[0]["type"], "image")
        self.assertEqual(photo[0]["source"]["media_type"], "image/jpeg")
        parsed = parse_purchase_order({
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": (
                '{"po_number": "PO-1", "lines": [{"sku": "ABC", "qty": 2, "description": "Battery"}]}'
            )}],
        })
        self.assertEqual(parsed["po_number"], "PO-1")
        self.assertEqual(parsed["lines"][0]["qty"], 2)
        with self.assertRaises(PoReadError):
            parse_purchase_order({"stop_reason": "max_tokens", "content": []})

    def test_claude_json_fills_the_review_from_the_description(self):
        self.env["ir.config_parameter"].sudo().set_param("int_sale.anthropic_api_key", "sk-test-not-sent")

        def fake(blocks, api_key, poster=None):
            self.assertEqual(api_key, "sk-test-not-sent")
            self.assertNotIn("sk-test-not-sent", str(blocks))
            return {
                "po_number": "PO-44",
                "lines": [
                    {"sku": "DEALER-PART", "qty": 4, "description": "Widget INT-PORTAL-SVC"},
                    {"sku": "NO-SUCH-99", "qty": None, "description": "Missing"},
                ],
            }

        with patch("odoo.addons.int_sale_customizations.models.sale_order.read_purchase_order", fake):
            po_number, lines = self.env["sale.order"]._int_po_from_claude(b"%PDF-1.4", "Order.pdf", False)
        self.assertEqual(po_number, "PO-44")
        self.assertEqual(lines[0]["sku"], "INT-PORTAL-SVC")
        self.assertEqual(lines[0]["qty"], 4)
        self.assertTrue(lines[0]["product_id"])
        self.assertEqual(lines[1]["sku"], "NO-SUCH-99")
        self.assertIn("Unknown", lines[1]["reason"])

    def test_claude_is_skipped_without_a_key_and_after_a_failure(self):
        SaleOrder = self.env["sale.order"]
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.anthropic_key", "")
        params.set_param("int_sale.anthropic_api_key", "")

        def explode(*args, **kwargs):
            raise AssertionError("Claude was called")

        with patch.dict("os.environ", {"ODOO_AI_ANTHROPIC_TOKEN": ""}):
            with patch("odoo.addons.int_sale_customizations.models.sale_order.read_purchase_order", explode):
                self.assertIsNone(SaleOrder._int_po_from_claude(b"%PDF-1.4", "Order.pdf", False))
        self.env["ir.config_parameter"].sudo().set_param("int_sale.anthropic_api_key", "sk-test")

        def fail(*args, **kwargs):
            raise PoReadError("status 500")

        with patch("odoo.addons.int_sale_customizations.models.sale_order.read_purchase_order", fail):
            self.assertIsNone(SaleOrder._int_po_from_claude(b"%PDF-1.4", "Order.pdf", False))
        params.set_param("ai.anthropic_key", "sk-ai")
        self.assertEqual(SaleOrder._int_po_anthropic_key(), "sk-ai")
        blocks = SaleOrder._int_po_claude_blocks(b"SKU,Qty\nINT-PORTAL-SVC,2\n", "order.csv")
        self.assertEqual(blocks[0]["type"], "text")
        self.assertIn("INT-PORTAL-SVC", blocks[0]["text"])

    def test_checkout_memo_is_cleaned_and_locked_once_placed(self):
        dealer = self.env["res.partner"].create({"name": "Memo Dealer", "is_company": True})
        cart = self.env["sale.order"].create({
            "partner_id": dealer.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 1})],
        })
        self.assertEqual(cart._int_set_checkout_memo("  Job 4471 – Smith van\r\nGate code 1234  "), "Job 4471 – Smith van\nGate code 1234")
        self.assertEqual(cart.int_memo, "Job 4471 – Smith van\nGate code 1234")
        self.assertFalse(cart.client_order_ref, "The Memo is not the PO #.")
        cart._int_set_checkout_memo("x" * 1500)
        self.assertEqual(len(cart.int_memo), 1000)
        cart._int_set_checkout_memo("   ")
        self.assertFalse(cart.int_memo)
        cart._int_set_checkout_memo("Keep me")
        cart.action_confirm()
        with self.assertRaises(UserError):
            cart._int_set_checkout_memo("Changed after placing")
        self.assertEqual(cart.int_memo, "Keep me")
        self.assertFalse(cart.copy().int_memo, "A copied order starts without the memo.")

    def test_checkout_memo_is_searchable_and_exported(self):
        dealer = self.env["res.partner"].create({"name": "Memo Search Dealer", "is_company": True})
        order = self._order(dealer, "PO-MEMO")
        order.int_memo = "Henderson cabin build"
        SaleOrder = self.env["sale.order"]
        for search_in in ("memo", "all"):
            domain = SaleOrder._int_portal_order_domain(dealer, search="cabin", search_in=search_in)
            self.assertIn(order, SaleOrder.search(domain))
        domain = SaleOrder._int_portal_order_domain(dealer, search="cabin", search_in="po")
        self.assertNotIn(order, SaleOrder.search(domain))
        header = order._int_export_header()
        rows = order._int_export_rows()
        self.assertEqual(rows[0][header.index("Memo")], "Henderson cabin build")
        self.assertEqual(len(rows[0]), len(header))

    def test_checkout_memo_appears_in_my_orders_checkout_and_the_form(self):
        orders = self.env.ref("sale.portal_my_orders").get_combined_arch()
        self.assertIn("<th>Memo</th>", orders)
        self.assertIn("order.int_memo", orders)
        self.assertIn("value=\"memo\"", orders)
        layout = self.env.ref("website_sale.checkout_layout").get_combined_arch()
        self.assertIn("js-int-checkout-memo", layout)
        self.assertIn("int_memo_shown", layout)
        buttons = self.env.ref("website_sale.navigation_buttons").get_combined_arch()
        self.assertIn("js-int-checkout-memo-copy", buttons)
        form = self.env.ref("sale.view_order_form").get_combined_arch()
        self.assertIn('name="int_memo"', form)
        for report in ("sale.report_saleorder_document", "int_sale_customizations.report_saleorder_quote_document"):
            self.assertNotIn("int_memo", self.env.ref(report).get_combined_arch(), "The Memo is not printed.")
