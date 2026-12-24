from odoo import api, fields, models
from odoo.fields import Command

from .contact_tags import DEALER_TAG, RETAIL_TAG, VENDOR_TAG

# The Customers and Vendors apps open their lists with {'int_contact_list': <key>}; New tags the contact.
LIST_TAGS = {"retail": RETAIL_TAG, "wholesale": DEALER_TAG, "vendor": VENDOR_TAG}
# Customers → All opens with this key instead, and the form asks Retail or Wholesale.
ASK_CUSTOMER_LIST = "int_ask_customer_list"


class ResPartner(models.Model):
    _inherit = "res.partner"

    int_new_customer_list = fields.Selection(
        [("retail", "Retail"), ("wholesale", "Wholesale")],
        string="Customer list",
        compute="_compute_int_new_customer_list",
        inverse="_inverse_int_new_customer_list",
        help="Customers → All: picks the Retail or RVSB Dealer tag for a new contact.",
    )

    def _compute_int_new_customer_list(self):
        for partner in self:
            partner.int_new_customer_list = False

    def _inverse_int_new_customer_list(self):
        """Nothing to store: the onchange has already put the tag in Tags."""

    @api.onchange("int_new_customer_list")
    def _onchange_int_new_customer_list(self):
        choice = self.int_new_customer_list
        if not choice:
            return
        other = RETAIL_TAG if choice == "wholesale" else DEALER_TAG
        kept = self.category_id.filtered(lambda category: category.name != other)
        self.category_id = kept | self._int_category(LIST_TAGS[choice])

    @api.model
    def default_get(self, fields):
        result = super().default_get(fields)
        tag = LIST_TAGS.get(self.env.context.get("int_contact_list"))
        # A person added inside a company form takes the company's tags when saved.
        if tag and "category_id" in fields and not self.env.context.get("default_parent_id"):
            result["category_id"] = [Command.set([self._int_category(tag).id])]
        return result
