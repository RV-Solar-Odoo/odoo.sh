from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeliveryContact(TransactionCase):

    def test_outgoing_delivery_lists_delivery_addresses_only(self):
        arch = self.env.ref("int_inventory_customizations.view_picking_form_delivery_contact").arch
        self.assertIn("picking_type_code == 'outgoing'", arch)
        self.assertIn("('type', '=', 'delivery')", arch)
        self.assertIn("Retail", arch)
        self.assertIn("('parent_id', '=', False)", arch)
        self.assertIn("('id', '=', partner_id)", arch)
