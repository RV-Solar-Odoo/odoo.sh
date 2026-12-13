from odoo import _, api, models
from odoo.exceptions import ValidationError
from odoo.fields import Command

RETAIL_TAG = "Retail"
VENDOR_TAG = "Vendor"
EMPLOYEE_TAG = "Employee"
DEALER_TAG = "RVSB Dealer"
EXTRA_DEALER_TAG = "RVSB Dealer - Additional Contact"
COMPANY_TAGS = frozenset({RETAIL_TAG, VENDOR_TAG, DEALER_TAG})
ROLE_TAGS = frozenset({RETAIL_TAG, VENDOR_TAG, DEALER_TAG, EMPLOYEE_TAG})
ADDRESS_TYPES = ("invoice", "delivery", "other", "private")

TAG_XMLIDS = {
    RETAIL_TAG: "int_contacts_customizations.partner_category_retail",
    VENDOR_TAG: "int_contacts_customizations.partner_category_vendor",
    EMPLOYEE_TAG: "int_contacts_customizations.partner_category_employee",
    EXTRA_DEALER_TAG: "int_contacts_customizations.partner_category_extra_dealer",
}


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _int_category(self, name):
        """The contact tag with this name, created if it is missing."""
        xmlid = TAG_XMLIDS.get(name)
        if xmlid:
            category = self.env.ref(xmlid, raise_if_not_found=False)
            if category:
                return category
        category = self.env["res.partner.category"].sudo().search(
            [("name", "=", name)], order="id", limit=1,
        )
        if not category:
            category = self.env["res.partner.category"].sudo().create({"name": name})
        return category

    def _int_tag_names(self):
        """Tag names on this contact and on its company contact."""
        self.ensure_one()
        commercial = self.commercial_partner_id
        return set((self.category_id | commercial.category_id).mapped("name"))

    def _int_is_public_partner(self):
        self.ensure_one()
        public = self.env.ref("base.public_user", raise_if_not_found=False)
        if not public:
            return False
        return self.commercial_partner_id == public.partner_id.commercial_partner_id

    def _int_is_wholesale_contact(self):
        """True when this contact or its company carries the RVSB Dealer tag."""
        self.ensure_one()
        return DEALER_TAG in self._int_tag_names()

    def _int_link_tags(self, names):
        """Add these tags on the company contact. A rank of 0 becomes 1."""
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial or commercial._int_is_public_partner():
                continue
            commands = []
            for name in names:
                if name == RETAIL_TAG and DEALER_TAG in names:
                    continue
                category = self._int_category(name)
                if category not in commercial.category_id:
                    commands.append(Command.link(category.id))
            if DEALER_TAG in names:
                retail = commercial.category_id.filtered(lambda category: category.name == RETAIL_TAG)
                commands.extend(Command.unlink(category.id) for category in retail)
            if commands:
                commercial.with_context(int_skip_tag_rank=True).write({
                    "category_id": commands,
                })
            commercial._int_drop_retail_when_dealer()
            commercial._int_sync_ranks_from_tags()
            commercial._int_copy_role_tags_down()

    def _int_copy_company_tags_up(self):
        """Retail, Vendor, and RVSB Dealer on a person also sit on the company."""
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial or partner == commercial:
                continue
            names = [
                category.name
                for category in partner.category_id
                if category.name in COMPANY_TAGS and category not in commercial.category_id
            ]
            if names:
                commercial._int_link_tags(names)

    @api.constrains("category_id")
    def _int_check_customer_segment(self):
        """A contact is Retail or RVSB Dealer, not both."""
        for partner in self:
            names = set(partner.category_id.mapped("name"))
            if RETAIL_TAG in names and DEALER_TAG in names:
                raise ValidationError(_(
                    "%(name)s can't be both Retail and RVSB Dealer. Remove one of those tags.",
                    name=partner.display_name,
                ))

    def _int_drop_retail_when_dealer(self):
        """RVSB Dealer replaces Retail. A dealer stays on the wholesale list."""
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial or DEALER_TAG not in commercial._int_tag_names():
                continue
            people = commercial | commercial.child_ids.filtered(
                lambda child: child.type not in ADDRESS_TYPES
            )
            for person in people:
                retail = person.category_id.filtered(lambda category: category.name == RETAIL_TAG)
                if retail:
                    person.with_context(int_skip_tag_rank=True).write({
                        "category_id": [Command.unlink(category.id) for category in retail],
                    })
            commercial._int_copy_role_tags_down()

    def _int_dealer_people(self, commercial):
        """People at this company. Invoice and delivery addresses are not people."""
        return self.env["res.partner"].sudo().with_context(active_test=False).search([
            ("id", "child_of", commercial.id),
            ("id", "!=", commercial.id),
            ("is_company", "=", False),
            ("type", "not in", ADDRESS_TYPES),
        ])

    def _int_mark_people_extra(self, people):
        """These people are additional dealer contacts, not dealers and not retail."""
        people = people.sudo()
        if not people:
            return
        extra = self._int_category(EXTRA_DEALER_TAG)
        for person in people:
            commands = []
            if extra not in person.category_id:
                commands.append(Command.link(extra.id))
            drop = person.category_id.filtered(
                lambda category: category.name in (RETAIL_TAG, DEALER_TAG)
            )
            commands.extend(Command.unlink(category.id) for category in drop)
            if commands:
                person.with_context(int_skip_tag_rank=True).write({
                    "category_id": commands,
                })

    def _int_mark_dealer_people_as_extra(self):
        """People under an RVSB Dealer take the additional-contact tag."""
        partners = self.sudo()
        if not partners:
            partners = self.env["res.partner"].sudo().search([
                ("category_id.name", "=", DEALER_TAG),
            ]).commercial_partner_id
        partners._int_copy_role_tags_down()

    def _int_copy_role_tags_down(self):
        """People at a retail or vendor company keep that tag.

        People at an RVSB Dealer are additional contacts. The company keeps
        RVSB Dealer, so the account stays on wholesale orders. The people do not.
        """
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial:
                continue
            if DEALER_TAG in commercial.category_id.mapped("name"):
                self._int_mark_people_extra(self._int_dealer_people(commercial))
                continue
            targets = partner.child_ids if partner == commercial else partner
            targets = targets.filtered(
                lambda child: (
                    child != commercial
                    and child.type not in ADDRESS_TYPES
                    and EXTRA_DEALER_TAG not in child.category_id.mapped("name")
                )
            )
            role = commercial.category_id.filtered(lambda category: category.name in ROLE_TAGS)
            for child in targets:
                missing = role - child.category_id
                if missing:
                    child.with_context(int_skip_tag_rank=True).write({
                        "category_id": [Command.link(category.id) for category in missing],
                    })

    def _int_strip_transacting_tags_from_extra_contacts(self):
        """An additional dealer contact keeps that tag and not Retail or RVSB Dealer.

        The company keeps RVSB Dealer, so the account still shows on wholesale orders.
        """
        partners = self.sudo()
        if not partners:
            partners = self.env["res.partner"].sudo().search([
                ("category_id.name", "=", EXTRA_DEALER_TAG),
            ])
        for partner in partners:
            commercial = partner.commercial_partner_id or partner
            people = partner | commercial.child_ids
            for person in people:
                if EXTRA_DEALER_TAG not in person.category_id.mapped("name"):
                    continue
                if person.is_company:
                    extra = person.category_id.filtered(
                        lambda category: category.name == EXTRA_DEALER_TAG
                    )
                    person.with_context(int_skip_tag_rank=True).write({
                        "category_id": [Command.unlink(category.id) for category in extra],
                    })
                    continue
                drop = person.category_id.filtered(
                    lambda category: category.name in (RETAIL_TAG, DEALER_TAG)
                )
                if drop:
                    person.with_context(int_skip_tag_rank=True).write({
                        "category_id": [Command.unlink(category.id) for category in drop],
                    })

    def _int_without_extra_contacts(self, domain):
        """Keep additional dealer contacts out of a customer or vendor list."""
        return [
            "&",
            "!", ("category_id.name", "=", EXTRA_DEALER_TAG),
            *domain,
        ]

    def _int_tag_from_ranks(self):
        """A contact created from a customer or vendor list gets that tag.

        RVSB Dealer is not one of those tags. A new lead, and a name typed on
        the wholesale list, stay untagged until the dealer application is approved.
        """
        if self.env.context.get("int_customer_segment") == "wholesale":
            return
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial or commercial._int_is_public_partner():
                continue
            names = commercial._int_tag_names()
            customer = partner.customer_rank or commercial.customer_rank
            supplier = partner.supplier_rank or commercial.supplier_rank
            if customer and DEALER_TAG not in names and RETAIL_TAG not in names:
                commercial._int_link_tags([RETAIL_TAG])
            if supplier and VENDOR_TAG not in names:
                commercial._int_link_tags([VENDOR_TAG])

    def _int_sync_ranks_from_tags(self):
        """Retail and RVSB Dealer mean a customer. Vendor means a vendor.

        The lists follow the tag. A tag still raises a 0 rank to 1, and a
        higher rank stays, because Odoo uses that count on posted invoices.
        """
        if self.env.context.get("int_skip_tag_rank"):
            return
        for partner in self.sudo():
            commercial = partner.commercial_partner_id
            if not commercial:
                continue
            names = partner._int_tag_names()
            vals = {}
            if (RETAIL_TAG in names or DEALER_TAG in names) and commercial.customer_rank < 1:
                vals["customer_rank"] = 1
            if VENDOR_TAG in names and commercial.supplier_rank < 1:
                vals["supplier_rank"] = 1
            if vals:
                commercial.with_context(int_skip_tag_rank=True).write(vals)

    @api.model
    def _int_retail_customer_domain(self):
        """Customers that are not RVSB Dealers."""
        return self._int_without_extra_contacts([
            "&",
            "!", "|",
            ("commercial_partner_id.category_id.name", "=", DEALER_TAG),
            ("category_id.name", "=", DEALER_TAG),
            "|",
            ("commercial_partner_id.category_id.name", "=", RETAIL_TAG),
            ("category_id.name", "=", RETAIL_TAG),
        ])

    @api.model
    def _int_wholesale_customer_domain(self):
        return self._int_without_extra_contacts([
            "|",
            ("commercial_partner_id.category_id.name", "=", DEALER_TAG),
            ("category_id.name", "=", DEALER_TAG),
        ])

    @api.model
    def _int_vendor_domain(self):
        return self._int_without_extra_contacts([
            "|",
            ("commercial_partner_id.category_id.name", "=", VENDOR_TAG),
            ("category_id.name", "=", VENDOR_TAG),
        ])

    @api.model
    def _int_employee_domain(self):
        return [
            "|",
            ("category_id.name", "=", EMPLOYEE_TAG),
            ("commercial_partner_id.category_id.name", "=", EMPLOYEE_TAG),
        ]

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        if self.env.context.get("int_skip_tag_rank"):
            return partners
        partners._int_copy_company_tags_up()
        partners._int_tag_from_ranks()
        partners._int_sync_ranks_from_tags()
        partners._int_copy_role_tags_down()
        partners._int_strip_transacting_tags_from_extra_contacts()
        return partners

    def write(self, vals):
        result = super().write(vals)
        if self.env.context.get("int_skip_tag_rank"):
            return result
        if any(key in vals for key in ("customer_rank", "supplier_rank")):
            self._int_tag_from_ranks()
        if "category_id" in vals or "parent_id" in vals:
            self._int_copy_company_tags_up()
            self._int_drop_retail_when_dealer()
            self._int_sync_ranks_from_tags()
            self._int_copy_role_tags_down()
            self._int_strip_transacting_tags_from_extra_contacts()
        return result

    def _int_backfill_contact_tags(self):
        """Tag existing companies from orders, bills, ranks, and dealer pricelists.

        A dealer pricelist, or the RVSB Dealer tag, wins over Retail.
        An internal login is tagged Employee separately. Anyone else is left for someone to tag by hand.
        """
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        public = self.env.ref("base.public_user", raise_if_not_found=False)
        public_commercial = public.partner_id.commercial_partner_id if public else Partner.browse()
        if self:
            self._int_copy_company_tags_up()
            commercials = self.commercial_partner_id
        else:
            tagged = Partner.search([("category_id.name", "in", list(COMPANY_TAGS))])
            tagged._int_copy_company_tags_up()
            commercials = Partner.search([]).commercial_partner_id

        customer_ids = set()
        vendor_ids = set()
        if "sale.order" in self.env.registry:
            orders = self.env["sale.order"].sudo().search([])
            customer_ids |= set(orders.partner_id.commercial_partner_id.ids)
        if "purchase.order" in self.env.registry:
            purchases = self.env["purchase.order"].sudo().search([])
            vendor_ids |= set(purchases.partner_id.commercial_partner_id.ids)
        if "account.move" in self.env.registry:
            Move = self.env["account.move"].sudo()
            customer_moves = Move.search([
                ("move_type", "in", ("out_invoice", "out_refund", "out_receipt")),
            ])
            vendor_moves = Move.search([
                ("move_type", "in", ("in_invoice", "in_refund", "in_receipt")),
            ])
            customer_ids |= set(customer_moves.commercial_partner_id.ids)
            vendor_ids |= set(vendor_moves.commercial_partner_id.ids)
        if "customer_rank" in Partner._fields:
            customer_ids |= set(Partner.search([("customer_rank", ">", 0)]).commercial_partner_id.ids)
            vendor_ids |= set(Partner.search([("supplier_rank", ">", 0)]).commercial_partner_id.ids)

        public_lists = {}
        has_pricelist = (
            "specific_property_product_pricelist" in Partner._fields
            and "property_product_pricelist" in Partner._fields
            and public_commercial
        )
        if has_pricelist:
            for company in self.env["res.company"].sudo().search([]):
                public_lists[company.id] = public_commercial.with_company(company).property_product_pricelist

        for commercial in commercials:
            if not commercial or commercial == public_commercial:
                continue
            dealer = commercial._int_is_wholesale_contact()
            if not dealer and has_pricelist:
                for company_id, public_list in public_lists.items():
                    # An assigned pricelist, not the company fallback. Retail
                    # contacts usually have no pricelist of their own.
                    current = commercial.with_company(company_id).specific_property_product_pricelist
                    if current and public_list and current != public_list:
                        dealer = True
                        break
            names = []
            if dealer:
                retail = commercial.category_id.filtered(lambda category: category.name == RETAIL_TAG)
                if retail:
                    commercial.with_context(int_skip_tag_rank=True).write({
                        "category_id": [Command.unlink(category.id) for category in retail],
                    })
                names.append(DEALER_TAG)
            elif commercial.id in customer_ids:
                names.append(RETAIL_TAG)
            if commercial.id in vendor_ids:
                names.append(VENDOR_TAG)
            if names:
                commercial._int_link_tags(names)
        return True
