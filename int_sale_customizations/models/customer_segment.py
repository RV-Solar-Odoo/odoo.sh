from odoo import api, fields, models

from odoo.addons.int_contacts_customizations.models.contact_tags import RETAIL_TAG


class SaleOrder(models.Model):
    _inherit = "sale.order"

    int_customer_segment = fields.Selection(
        [
            ("retail", "Retail"),
            ("wholesale", "Wholesale"),
        ],
        string="Customer list",
        default="retail",
        required=True,
        copy=True,
    )

    @api.onchange("int_customer_segment")
    def _onchange_int_customer_segment(self):
        for order in self:
            partner = order.partner_id
            if not partner:
                continue
            wholesale = partner._int_is_wholesale_contact()
            if (order.int_customer_segment == "wholesale") != wholesale:
                order.partner_id = False

    def _int_tag_sale_customers(self):
        """A sales order customer is Retail unless they are already a dealer."""
        for order in self:
            partner = order.partner_id
            if not partner or partner._int_is_public_partner():
                continue
            if partner._int_is_wholesale_contact():
                continue
            partner._int_link_tags([RETAIL_TAG])

    def _int_set_customer_segment_from_partner(self):
        if self.env.context.get("int_skip_segment"):
            return
        for order in self:
            partner = order.partner_id
            if not partner:
                continue
            segment = "wholesale" if partner._int_is_wholesale_contact() else "retail"
            if order.int_customer_segment != segment:
                order.with_context(int_skip_segment=True).write({
                    "int_customer_segment": segment,
                })

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        orders._int_tag_sale_customers()
        orders._int_set_customer_segment_from_partner()
        return orders

    def write(self, vals):
        result = super().write(vals)
        if self.env.context.get("int_skip_segment"):
            return result
        if "partner_id" in vals:
            self._int_tag_sale_customers()
            if "int_customer_segment" not in vals:
                self._int_set_customer_segment_from_partner()
        return result

    def action_confirm(self):
        result = super().action_confirm()
        self._int_tag_sale_customers()
        return result
