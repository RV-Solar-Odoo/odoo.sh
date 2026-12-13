from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTicketCustomer(TransactionCase):

    def test_a_new_ticket_customer_is_created_as_a_customer(self):
        arch = self.env.ref("int_helpdesk_customizations.helpdesk_ticket_view_form_customer").arch
        self.assertIn("res_partner_search_mode", arch)
        self.assertIn("RVSB Dealer", arch)
        self.assertIn("RVSB Dealer - Additional Contact", arch)
        quick = self.env.ref("int_helpdesk_customizations.quick_create_ticket_form_customer").arch
        self.assertIn("res_partner_search_mode", quick)

    def test_customer_search_mode_tags_the_new_contact_retail(self):
        partner = self.env["res.partner"].with_context(res_partner_search_mode="customer").create({
            "name": "Ticket Customer",
        })
        self.assertIn("Retail", partner.category_id.mapped("name"))
        self.assertEqual(partner.customer_rank, 1)
