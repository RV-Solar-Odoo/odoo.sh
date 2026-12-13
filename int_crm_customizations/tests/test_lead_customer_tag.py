from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestLeadCustomerTag(TransactionCase):

    def test_converting_a_lead_tags_the_company_retail(self):
        lead = self.env["crm.lead"].create({
            "name": "Retail lead",
            "contact_name": "Pat Retail",
            "partner_name": "Pat Retail Co",
            "type": "opportunity",
        })
        partner = lead._create_customer()
        company = partner.commercial_partner_id
        self.assertIn("Retail", company.category_id.mapped("name"))
        self.assertNotIn("RVSB Dealer", company.category_id.mapped("name"))
        self.assertEqual(company.customer_rank, 1)
        arch = self.env.ref("int_crm_customizations.crm_lead_view_form_tax_exemption").arch
        self.assertIn("Retail", arch)
        self.assertIn("RVSB Dealer", arch)

    def test_converting_under_a_dealer_does_not_add_retail(self):
        dealer = self.env["res.partner"].create({"name": "Lead Dealer Co", "is_company": True})
        dealer._int_link_tags(["RVSB Dealer"])
        lead = self.env["crm.lead"].create({
            "name": "Dealer lead",
            "contact_name": "Dee Seller",
            "type": "opportunity",
        })
        partner = lead._create_customer(with_parent=dealer)
        self.assertEqual(partner.commercial_partner_id, dealer)
        self.assertNotIn("Retail", dealer.category_id.mapped("name"))
        self.assertIn("RVSB Dealer", dealer.category_id.mapped("name"))
        self.assertIn("RVSB Dealer - Additional Contact", partner.category_id.mapped("name"))
        self.assertNotIn("RVSB Dealer", partner.category_id.mapped("name"))
