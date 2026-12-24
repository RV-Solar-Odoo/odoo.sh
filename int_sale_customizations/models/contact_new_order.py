from odoo import _, api, fields, models
from odoo.tools.misc import clean_context

from odoo.addons.int_contacts_customizations.models.contact_tags import (
    DEALER_TAG,
    EMPLOYEE_TAG,
    RETAIL_TAG,
    VENDOR_TAG,
)

# Set by New Sales Order on the contact form: the order is confirmed when it is first saved with lines.
CONFIRM_ON_SAVE = "int_confirm_on_save"


class ResPartner(models.Model):
    _inherit = "res.partner"

    int_can_start_sale = fields.Boolean(compute="_compute_int_can_start_sale")

    @api.depends("type", "category_id", "commercial_partner_id.category_id")
    def _compute_int_can_start_sale(self):
        """Every contact except vendors and employees, unless they are also a customer."""
        for partner in self:
            if partner.type not in (False, "contact"):
                partner.int_can_start_sale = False
                continue
            names = partner._int_tag_names()
            customer = bool(names & {RETAIL_TAG, DEALER_TAG})
            partner.int_can_start_sale = customer or not names & {VENDOR_TAG, EMPLOYEE_TAG}

    def action_int_new_quote(self):
        return self._int_new_order_action(_("New Quote"))

    def action_int_new_sales_order(self):
        return self._int_new_order_action(_("New Sales Order"), confirm=True)

    def _int_new_order_action(self, name, confirm=False):
        """A new order for this contact. sale.order.default_get turns a person into company + contact."""
        self.ensure_one()
        context = {"default_partner_id": self.id}
        if confirm:
            context[CONFIRM_ON_SAVE] = True
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "sale.order",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": context,
        }


class SaleOrder(models.Model):
    _inherit = "sale.order"

    int_contact_id = fields.Many2one(
        "res.partner",
        string="Contact",
        compute="_compute_int_contact_id",
        store=True,
        readonly=False,
        index="btree_not_null",
        help="The person at the customer this order is for.",
    )

    @api.depends("partner_id")
    def _compute_int_contact_id(self):
        for order in self:
            contact = order.int_contact_id
            if contact and contact.commercial_partner_id != order.partner_id.commercial_partner_id:
                contact = False
            order.int_contact_id = contact

    @api.model
    def default_get(self, fields):
        """A new order started from a contact: the company is the customer, the person is the contact,
        and the Retail / Wholesale list matches, so the customer isn't cleared by that list."""
        result = super().default_get(fields)
        partner_id = result.get("partner_id")
        if not isinstance(partner_id, int):
            return result
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            return result
        commercial = partner.commercial_partner_id
        if commercial != partner and not partner.is_company and partner.type in (False, "contact"):
            result["partner_id"] = commercial.id
            if "int_contact_id" in fields:
                result["int_contact_id"] = partner.id
        if "int_customer_segment" in fields:
            result["int_customer_segment"] = (
                "wholesale" if partner._int_is_wholesale_contact() else "retail"
            )
        return result

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        if self.env.context.get(CONFIRM_ON_SAVE):
            to_confirm = orders.filtered(lambda order: order.state == "draft" and order.order_line)
            if to_confirm:
                to_confirm.with_context(clean_context(self.env.context), **{CONFIRM_ON_SAVE: False}).action_confirm()
        return orders
