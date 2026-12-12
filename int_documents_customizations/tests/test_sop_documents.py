from odoo.tests import TransactionCase, tagged

from ..models.documents_document import SOP_DIR, SOPS


@tagged("post_install", "-at_install")
class TestSopDocuments(TransactionCase):
    def test_every_sop_file_exists(self):
        for spec in SOPS:
            self.assertTrue((SOP_DIR / spec["filename"]).is_file(), spec["filename"])
        self.assertEqual(len({spec["key"] for spec in SOPS}), len(SOPS))

    def test_links_per_app(self):
        Document = self.env["documents.document"]
        Document._int_ensure_sop_documents()
        # Running it again must not duplicate anything.
        Document._int_ensure_sop_documents()
        self.assertEqual(
            Document.search_count([("int_sop_key", "!=", False)]), len(SOPS)
        )

        def labels(app):
            return [link["label"] for link in Document.int_sop_links(app)]

        self.assertEqual(labels("crm.crm_menu_root"), ["Dealer onboarding"])
        self.assertEqual(
            labels("helpdesk.menu_helpdesk_root"), ["Helpdesk tickets", "Returns"]
        )
        self.assertEqual(
            labels("purchase.menu_purchase_root"), ["Purchase orders", "New products"]
        )
        self.assertEqual(labels("accountant.menu_accounting"), ["Accounting"])
        self.assertEqual(
            labels("stock_barcode.stock_barcode_menu"),
            ["Receiving with barcodes", "Fulfillment pick and ship"],
        )
        self.assertIn("New products", labels("sale.sale_menu_root"))
        self.assertEqual(labels(""), [])
