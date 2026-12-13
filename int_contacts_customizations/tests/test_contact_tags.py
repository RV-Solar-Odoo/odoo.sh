from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_contacts_customizations.models.contact_tags import (
    DEALER_TAG,
    EMPLOYEE_TAG,
    EXTRA_DEALER_TAG,
    RETAIL_TAG,
    VENDOR_TAG,
)


@tagged("post_install", "-at_install")
class TestContactTags(TransactionCase):

    def test_retail_and_vendor_tags_raise_a_zero_rank_to_one(self):
        partner = self.env["res.partner"].create({"name": "Rank From Tags"})
        self.assertEqual(partner.customer_rank, 0)
        self.assertEqual(partner.supplier_rank, 0)
        partner._int_link_tags([RETAIL_TAG, VENDOR_TAG])
        self.assertEqual(partner.customer_rank, 1)
        self.assertEqual(partner.supplier_rank, 1)
        partner.sudo().write({"customer_rank": 5})
        partner._int_link_tags([RETAIL_TAG])
        self.assertEqual(partner.customer_rank, 5)

    def test_removing_a_tag_leaves_the_rank(self):
        partner = self.env["res.partner"].create({"name": "Tag Removed"})
        partner._int_link_tags([RETAIL_TAG])
        partner.write({"category_id": [Command.clear()]})
        self.assertEqual(partner.customer_rank, 1)
        self.assertNotIn(partner, self.env["res.partner"].search(partner._int_retail_customer_domain()))

    def test_employee_tag_does_not_change_ranks(self):
        partner = self.env["res.partner"].create({"name": "Office Employee"})
        partner._int_link_tags([EMPLOYEE_TAG])
        self.assertEqual(partner.customer_rank, 0)
        self.assertEqual(partner.supplier_rank, 0)
        self.assertIn(partner, self.env["res.partner"].search(partner._int_employee_domain()))
        self.assertNotIn(partner, self.env["res.partner"].search(partner._int_retail_customer_domain()))

    def test_customer_dropdown_create_adds_retail_and_a_dealer_child_does_not(self):
        created = self.env["res.partner"].with_context(res_partner_search_mode="customer").create({
            "name": "Dropdown Retail",
        })
        self.assertIn(RETAIL_TAG, created.category_id.mapped("name"))
        self.assertEqual(created.customer_rank, 1)

        dealer = self.env["res.partner"].create({"name": "Dropdown Dealer", "is_company": True})
        dealer._int_link_tags([DEALER_TAG])
        child = self.env["res.partner"].with_context(res_partner_search_mode="customer").create({
            "name": "Dealer Staff",
            "parent_id": dealer.id,
        })
        self.assertNotIn(RETAIL_TAG, dealer.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, child.category_id.mapped("name"))
        self.assertIn(EXTRA_DEALER_TAG, child.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, child.category_id.mapped("name"))
        self.assertIn(DEALER_TAG, dealer.category_id.mapped("name"))
        self.assertTrue(child._int_is_wholesale_contact())
        self.assertNotIn(child, self.env["res.partner"].search(child._int_wholesale_customer_domain()))

    def test_wholesale_dropdown_create_adds_the_dealer_tag(self):
        created = self.env["res.partner"].with_context(
            res_partner_search_mode="customer",
            int_customer_segment="wholesale",
        ).create({"name": "New Wholesale"})
        self.assertIn(DEALER_TAG, created.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, created.category_id.mapped("name"))
        self.assertEqual(created.customer_rank, 1)
        self.assertIn(created, self.env["res.partner"].search(created._int_wholesale_customer_domain()))
        self.assertNotIn(created, self.env["res.partner"].search(created._int_retail_customer_domain()))

    def test_vendor_dropdown_create_adds_the_vendor_tag(self):
        created = self.env["res.partner"].with_context(res_partner_search_mode="supplier").create({
            "name": "Dropdown Vendor",
        })
        self.assertIn(VENDOR_TAG, created.category_id.mapped("name"))
        self.assertEqual(created.supplier_rank, 1)
        self.assertIn(created, self.env["res.partner"].search(created._int_vendor_domain()))

    def test_a_company_tag_on_a_person_is_copied_to_the_company(self):
        company = self.env["res.partner"].create({"name": "Tag Company", "is_company": True})
        person = self.env["res.partner"].create({
            "name": "Tag Person",
            "parent_id": company.id,
        })
        person.write({"category_id": [Command.link(person._int_category(RETAIL_TAG).id)]})
        self.assertIn(RETAIL_TAG, company.category_id.mapped("name"))
        self.assertEqual(company.customer_rank, 1)

    def test_a_dealer_tag_replaces_retail_and_a_rank_adds_the_tag(self):
        partner = self.env["res.partner"].create({"name": "Became Dealer", "is_company": True})
        person = self.env["res.partner"].create({
            "name": "Dealer Person",
            "parent_id": partner.id,
        })
        partner._int_link_tags([RETAIL_TAG])
        self.assertIn(RETAIL_TAG, person.category_id.mapped("name"))
        partner._int_link_tags([DEALER_TAG])
        self.assertIn(DEALER_TAG, partner.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, partner.category_id.mapped("name"))
        self.assertIn(EXTRA_DEALER_TAG, person.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, person.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, person.category_id.mapped("name"))

        invoiced = self.env["res.partner"].create({"name": "Invoiced Later", "is_company": True})
        invoiced.sudo().write({"customer_rank": 1, "supplier_rank": 1})
        self.assertIn(RETAIL_TAG, invoiced.category_id.mapped("name"))
        self.assertIn(VENDOR_TAG, invoiced.category_id.mapped("name"))

    def test_an_additional_dealer_contact_is_not_a_customer_on_an_order(self):
        company = self.env["res.partner"].create({"name": "Extra Dealer Co", "is_company": True})
        company._int_link_tags([DEALER_TAG])
        person = self.env["res.partner"].create({
            "name": "Shop Helper",
            "parent_id": company.id,
            "type": "contact",
        })
        address = self.env["res.partner"].create({
            "name": "Shop Dock",
            "parent_id": company.id,
            "type": "delivery",
        })
        self.assertIn(EXTRA_DEALER_TAG, person.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, person.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, person.category_id.mapped("name"))
        self.assertNotIn(EXTRA_DEALER_TAG, address.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, address.category_id.mapped("name"))
        self.assertIn(DEALER_TAG, company.category_id.mapped("name"))
        person.write({"category_id": [Command.unlink(person._int_category(EXTRA_DEALER_TAG).id)]})
        self.assertIn(EXTRA_DEALER_TAG, person.category_id.mapped("name"))
        person.write({"category_id": [Command.link(person._int_category(DEALER_TAG).id)]})
        self.assertNotIn(DEALER_TAG, person.category_id.mapped("name"))
        self.assertIn(EXTRA_DEALER_TAG, person.category_id.mapped("name"))
        account = self.env["res.partner"].create({"name": "Solo Dealer"})
        account._int_link_tags([DEALER_TAG])
        self.assertIn(DEALER_TAG, account.category_id.mapped("name"))
        self.assertNotIn(EXTRA_DEALER_TAG, account.category_id.mapped("name"))
        Partner = self.env["res.partner"]
        self.assertIn(company, Partner.search(Partner._int_wholesale_customer_domain()))
        self.assertNotIn(person, Partner.search(Partner._int_wholesale_customer_domain()))
        self.assertIn(account, Partner.search(Partner._int_wholesale_customer_domain()))
        person.sudo().write({"customer_rank": 3})
        self.assertNotIn(person, Partner.search(Partner._int_retail_customer_domain()))

    def test_a_vendor_is_not_a_customer_until_they_have_a_customer_tag(self):
        vendor = self.env["res.partner"].create({"name": "Parts Vendor", "is_company": True})
        vendor._int_link_tags([VENDOR_TAG])
        Partner = self.env["res.partner"]
        self.assertIn(vendor, Partner.search(Partner._int_vendor_domain()))
        self.assertNotIn(vendor, Partner.search(Partner._int_retail_customer_domain()))
        self.assertNotIn(vendor, Partner.search(Partner._int_wholesale_customer_domain()))
        vendor._int_link_tags([RETAIL_TAG])
        self.assertIn(RETAIL_TAG, vendor.category_id.mapped("name"))
        self.assertIn(VENDOR_TAG, vendor.category_id.mapped("name"))
        self.assertIn(vendor, Partner.search(Partner._int_retail_customer_domain()))
        self.assertIn(vendor, Partner.search(Partner._int_vendor_domain()))

    def test_retail_and_dealer_cannot_be_on_the_same_contact(self):
        partner = self.env["res.partner"].create({"name": "Both Segments", "is_company": True})
        partner._int_link_tags([RETAIL_TAG])
        dealer = partner._int_category(DEALER_TAG)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            partner.write({"category_id": [Command.link(dealer.id)]})
        self.assertIn(RETAIL_TAG, partner.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, partner.category_id.mapped("name"))
        partner._int_link_tags([DEALER_TAG])
        self.assertIn(DEALER_TAG, partner.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, partner.category_id.mapped("name"))

    def test_an_internal_login_is_an_employee_and_a_portal_login_is_not(self):
        staff = self.env["res.partner"].create({"name": "Office Staff", "email": "office-staff@example.com"})
        self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Office Staff",
            "login": "office-staff@example.com",
            "email": "office-staff@example.com",
            "partner_id": staff.id,
            "company_id": self.env.company.id,
            "company_ids": [Command.set([self.env.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        self.assertIn(EMPLOYEE_TAG, staff.category_id.mapped("name"))
        self.assertEqual(staff.customer_rank, 0)
        self.assertEqual(staff.supplier_rank, 0)

        portal = self.env["res.partner"].create({"name": "Portal Buyer", "email": "portal-buyer-tag@example.com"})
        self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Portal Buyer",
            "login": "portal-buyer-tag@example.com",
            "email": "portal-buyer-tag@example.com",
            "partner_id": portal.id,
            "company_id": self.env.company.id,
            "company_ids": [Command.set([self.env.company.id])],
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])],
        })
        self.assertNotIn(EMPLOYEE_TAG, portal.category_id.mapped("name"))

    def test_the_contacts_menu_lists_each_tag(self):
        parent = self.env.ref("contacts.res_partner_menu_contacts")
        self.assertFalse(parent.action)
        names = self.env["ir.ui.menu"].search([("parent_id", "=", parent.id)]).mapped("name")
        for label in ("All contacts", "Retail", "Wholesale", "Vendors", "Employees", "Additional contacts"):
            self.assertIn(label, names)
        self.assertFalse(self.env.ref("contacts.action_contacts").domain)
        retail = self.env.ref("int_contacts_customizations.action_contacts_retail")
        self.assertIn("Retail", retail.domain)
        self.assertIn("RVSB Dealer", retail.domain)
        self.assertIn("RVSB Dealer", self.env.ref("int_contacts_customizations.action_contacts_wholesale").domain)
        self.assertIn("Vendor", self.env.ref("int_contacts_customizations.action_contacts_vendors").domain)
        self.assertIn("Employee", self.env.ref("int_contacts_customizations.action_contacts_employees").domain)
        self.assertIn(
            "RVSB Dealer - Additional Contact",
            self.env.ref("int_contacts_customizations.action_contacts_additional").domain,
        )

    def test_the_contact_form_requires_a_tag(self):
        arch = self.env.ref("int_contacts_customizations.view_partner_form_tag_required").arch
        self.assertIn("category_id", arch)
        self.assertIn("invoice", arch)

    def test_backfill_uses_orders_and_a_dealer_pricelist(self):
        if "sale.order" not in self.env.registry:
            self.skipTest("sale is not installed")
        company = self.env.company
        buyer = self.env["res.partner"].create({"name": "Backfill Buyer", "is_company": True})
        self.env["sale.order"].create({"partner_id": buyer.id})
        buyer.write({"category_id": [Command.clear()]})
        buyer.sudo().write({"customer_rank": 0})

        public = self.env.ref("base.public_user").partner_id.commercial_partner_id
        public_list = self.env["product.pricelist"].create({
            "name": "Backfill Public",
            "company_id": company.id,
            "currency_id": company.currency_id.id,
        })
        dealer_list = self.env["product.pricelist"].create({
            "name": "Backfill Dealer",
            "company_id": company.id,
            "currency_id": company.currency_id.id,
        })
        public.with_company(company).specific_property_product_pricelist = public_list
        buyer.with_company(company).specific_property_product_pricelist = public_list
        dealer = self.env["res.partner"].create({"name": "Backfill Dealer Co", "is_company": True})
        dealer.with_company(company).specific_property_product_pricelist = dealer_list

        vendor = self.env["res.partner"].create({
            "name": "Backfill Vendor",
            "is_company": True,
            "supplier_rank": 1,
        })
        vendor.with_company(company).specific_property_product_pricelist = public_list
        vendor.write({"category_id": [Command.clear()]})

        (buyer | dealer | vendor)._int_backfill_contact_tags()
        self.assertIn(RETAIL_TAG, buyer.category_id.mapped("name"))
        self.assertNotIn(DEALER_TAG, buyer.category_id.mapped("name"))
        self.assertIn(DEALER_TAG, dealer.category_id.mapped("name"))
        self.assertNotIn(RETAIL_TAG, dealer.category_id.mapped("name"))
        self.assertIn(VENDOR_TAG, vendor.category_id.mapped("name"))
        self.assertEqual(buyer.customer_rank, 1)
