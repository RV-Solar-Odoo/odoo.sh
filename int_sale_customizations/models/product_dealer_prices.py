from markupsafe import Markup

from odoo import fields, models
from odoo.tools.misc import format_amount


class ProductPricelist(models.Model):
    _inherit = "product.pricelist"

    int_show_on_products = fields.Boolean(
        string="Show on Products",
        help="Show what this pricelist charges (for 1 unit) under Dealer Prices on the product form, "
             "and in the Dealer Prices column of the product list.",
    )


class ProductTemplate(models.Model):
    _inherit = "product.template"

    int_dealer_prices = fields.Char(
        string="Dealer Prices",
        compute="_compute_int_dealer_prices",
        groups="sales_team.group_sale_salesman",
    )
    int_dealer_prices_html = fields.Html(
        string="Dealer Prices",
        compute="_compute_int_dealer_prices",
        sanitize=False,
        groups="sales_team.group_sale_salesman",
    )

    def _int_dealer_pricelists(self):
        """Pricelists ticked Show on Products, for the current company or shared."""
        return self.env["product.pricelist"].search([
            ("int_show_on_products", "=", True),
            ("company_id", "in", [self.env.company.id, False]),
        ])

    def _int_dealer_price_rows(self):
        """{template id: [(pricelist, [(variant label or "", price), ...]), ...]} for 1 unit.

        One price per pricelist, unless the variants are priced differently: then one per variant.
        One pricing call per pricelist for all the templates' variants together.
        """
        pricelists = self._int_dealer_pricelists()
        variants = self.product_variant_ids
        prices = {pl: pl._get_products_price(variants, 1.0) for pl in pricelists}
        rows = {}
        for template in self:
            template_rows = []
            for pl in pricelists:
                per_variant = [
                    (variant, prices[pl].get(variant.id, 0.0)) for variant in template.product_variant_ids
                ]
                if not per_variant:
                    continue
                amounts = {pl.currency_id.round(price) for _variant, price in per_variant}
                if len(amounts) == 1:
                    template_rows.append((pl, [("", per_variant[0][1])]))
                else:
                    template_rows.append((pl, [
                        (variant.product_template_attribute_value_ids._get_combination_name() or variant.display_name, price)
                        for variant, price in per_variant
                    ]))
            rows[template.id] = template_rows
        return rows

    def _compute_int_dealer_prices(self):
        templates = self.filtered("id")
        rows = templates._int_dealer_price_rows() if templates else {}
        for template in self:
            template_rows = rows.get(template.id, [])
            if not template_rows:
                template.int_dealer_prices = False
                template.int_dealer_prices_html = False
                continue
            texts = []
            html = []
            for pl, lines in template_rows:
                amounts = [price for _label, price in lines]
                low = format_amount(self.env, min(amounts), pl.currency_id)
                high = format_amount(self.env, max(amounts), pl.currency_id)
                texts.append(f"{pl.name} {low}" if low == high else f"{pl.name} {low}–{high}")
                if len(lines) == 1:
                    html.append(Markup(
                        '<tr><td class="pe-4 text-muted">%s</td><td class="text-end fw-bold">%s</td></tr>'
                    ) % (pl.name, low))
                    continue
                html.append(Markup('<tr><td class="pe-4 text-muted" colspan="2">%s</td></tr>') % pl.name)
                for label, price in lines:
                    html.append(Markup(
                        '<tr><td class="ps-3 pe-4 text-muted">%s</td><td class="text-end fw-bold">%s</td></tr>'
                    ) % (label, format_amount(self.env, price, pl.currency_id)))
            template.int_dealer_prices = " · ".join(texts)
            template.int_dealer_prices_html = (
                Markup('<table class="o_int_dealer_prices"><tbody>%s</tbody></table>') % Markup("").join(html)
            )
