import io
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .res_partner import QUOTE_BASES, int_clean_percent, int_percent_text

MAX_QTY = 9999
MAX_PRICE = 10000000
MAX_NAME = 120
MAX_NOTES = 4000
CUSTOMER_PRICE_KEYS = ("id", "name", "sku", "price", "msrp", "map_missing")

_NAME_RE = re.compile(r"^Q(\d+)$")

_logger = logging.getLogger(__name__)


def int_pdf_with_title(pdf, title):
    """Return the PDF with its document title set, so a browser tab shows it, not the URL.

    Works with the pypdf / PyPDF2 versions odoo.tools.pdf supports. If the PDF can't
    be read, it is returned unchanged.
    """
    if not pdf or not title:
        return pdf
    from odoo.tools.pdf import PdfFileReader, PdfFileWriter
    try:
        reader = PdfFileReader(io.BytesIO(pdf), strict=False)
        writer = PdfFileWriter()
        append = getattr(writer, "append_pages_from_reader", None) or writer.appendPagesFromReader
        append(reader)
        add_metadata = getattr(writer, "add_metadata", None) or writer.addMetadata
        add_metadata({"/Title": title})
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - a plain PDF is better than an error page
        _logger.warning("Could not set the title on quote PDF %s", title, exc_info=True)
        return pdf


def _int_clean_text(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _int_clean_notes(value, limit):
    return (value or "").replace("\r\n", "\n").replace("\r", "\n").strip()[:limit]


def _int_clean_number(value, default=0.0, lowest=0.0, highest=MAX_PRICE):
    try:
        number = float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    if number < lowest:
        return lowest
    return min(number, highest)


def _int_clean_date(value):
    if not value:
        return False
    try:
        return fields.Date.to_date(str(value).strip())
    except (ValueError, TypeError):
        return False


class IntDealerQuote(models.Model):
    """A price a dealer gives their own customer.

    The customer pays MAP, MSRP, or a percent off MSRP (or a price the dealer typed).
    The dealer's wholesale cost is only for the margin on this screen. It is never
    part of the product search payload.
    """

    _name = "int.dealer.quote"
    _description = "Customer quote"
    _order = "create_date desc, id desc"

    name = fields.Char(required=True, copy=False)
    partner_id = fields.Many2one(
        "res.partner", string="Dealer", required=True, index=True, ondelete="restrict",
    )
    user_id = fields.Many2one(
        "res.users", string="Dealer User", ondelete="set null",
        help="The dealer's login that started the quote. Odoo's own Created by can be the system user.",
    )
    company_id = fields.Many2one("res.company", required=True, index=True)
    currency_id = fields.Many2one("res.currency", required=True)
    customer_name = fields.Char(string="Customer", required=True)
    customer_email = fields.Char(string="Email")
    customer_phone = fields.Char(string="Phone")
    customer_address_id = fields.Many2one(
        "res.partner", string="Customer address", ondelete="set null",
    )
    price_basis = fields.Selection(
        [("map", "MAP"), ("msrp", "MSRP"), ("discount", "Discount")],
        string="Customer price",
        required=True,
        default="map",
    )
    discount_percent = fields.Float(
        string="Discount %",
        digits=(16, 2),
        help="Percent off MSRP, copied from Quote Settings when the quote is created.",
    )
    line_ids = fields.One2many("int.dealer.quote.line", "quote_id", string="Lines", copy=True)
    notes = fields.Text(string="Memo")
    internal_memo = fields.Text(
        string="Internal Memo",
        help="For the dealer's team only. Never printed on the customer's quote.",
    )
    valid_until = fields.Date(string="Valid until")
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("sent", "Sent"),
            ("accepted", "Accepted"),
            ("converted", "Converted"),
        ],
        default="draft",
        required=True,
        copy=False,
    )
    amount_untaxed = fields.Monetary(compute="_compute_amount_untaxed")
    amount_tax = fields.Monetary(compute="_compute_amount_tax", string="Tax")
    amount_total = fields.Monetary(compute="_compute_amount_tax")
    margin_amount = fields.Monetary(compute="_compute_margin_amount", string="Product margin")
    savings_amount = fields.Monetary(compute="_compute_savings_total", string="Customer savings")

    @api.depends("line_ids.unit_price", "line_ids.quantity")
    def _compute_amount_untaxed(self):
        for quote in self:
            quote.amount_untaxed = sum(line.unit_price * line.quantity for line in quote.line_ids)

    @api.depends("line_ids.tax_amount", "amount_untaxed", "currency_id")
    def _compute_amount_tax(self):
        for quote in self:
            currency = quote.currency_id
            tax = sum(line.tax_amount for line in quote.line_ids)
            if currency:
                tax = currency.round(tax)
            quote.amount_tax = tax
            quote.amount_total = (quote.amount_untaxed or 0.0) + tax

    @api.depends("line_ids.savings_amount", "line_ids.quantity")
    def _compute_savings_total(self):
        for quote in self:
            quote.savings_amount = sum(
                (line.savings_amount or 0.0) * (line.quantity or 0.0) for line in quote.line_ids
            )

    @api.depends(
        "line_ids.unit_price", "line_ids.quantity", "line_ids.line_type", "line_ids.product_id",
    )
    def _compute_margin_amount(self):
        for quote in self:
            total = 0.0
            for line in quote.line_ids:
                if line.line_type != "product":
                    continue
                total += (line.unit_price - line.dealer_cost) * line.quantity
            quote.margin_amount = total

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            partner = self.env["res.partner"].browse(vals.get("partner_id")).exists()
            commercial = partner.commercial_partner_id if partner else partner
            if commercial and vals.get("partner_id") != commercial.id:
                vals["partner_id"] = commercial.id
            if not vals.get("name") and commercial:
                vals["name"] = self._int_next_name(commercial)
            if vals.get("price_basis") not in QUOTE_BASES:
                basis = commercial.int_quote_price_basis if commercial else "map"
                vals["price_basis"] = basis if basis in QUOTE_BASES else "map"
            if vals.get("price_basis") == "discount" and "discount_percent" not in vals:
                vals["discount_percent"] = int_clean_percent(
                    commercial.int_quote_discount if commercial else 0
                )
            elif vals.get("price_basis") != "discount":
                vals["discount_percent"] = 0.0
            elif "discount_percent" in vals:
                vals["discount_percent"] = int_clean_percent(vals.get("discount_percent"))
            if not vals.get("valid_until"):
                vals["valid_until"] = fields.Date.context_today(self) + timedelta(days=30)
            if not vals.get("currency_id") and vals.get("company_id"):
                company = self.env["res.company"].browse(vals["company_id"])
                vals["currency_id"] = company.currency_id.id
        return super().create(vals_list)

    def _int_customer_initials(self):
        self.ensure_one()
        words = (self.customer_name or "").split()
        return "".join(word[0] for word in words[:2]).upper() or "?"

    def _int_customer_summary(self):
        """"email · phone · city" for the folded customer row."""
        self.ensure_one()
        address = self.customer_address_id
        place = ", ".join(part for part in (address.city, address.state_id.code) if part) if address else ""
        parts = [self.customer_email, self.customer_phone, place or _("No address")]
        return " · ".join(part for part in parts if part)

    def _int_amounts(self):
        """(products, labor and other charges), for the totals card and the PDF."""
        self.ensure_one()
        products = sum(line.unit_price * line.quantity for line in self.line_ids if line.line_type == "product")
        return products, self.amount_untaxed - products

    def _int_product_lines(self):
        return self.line_ids.filtered(lambda line: line.line_type == "product")

    def _int_fee_lines(self):
        return self.line_ids.filtered(lambda line: line.line_type != "product")

    def _get_report_base_filename(self):
        self.ensure_one()
        return "Quote %s" % self.name

    def _int_pdf_title(self):
        """Browser tab title for the quote PDF: "Q0001 - Jeff"."""
        self.ensure_one()
        return " - ".join(part for part in (self.name, (self.customer_name or "").strip()) if part)

    def _int_basis_label(self):
        self.ensure_one()
        if self.price_basis == "discount":
            return _("%s off MSRP") % (f"{int_percent_text(self.discount_percent)}%",)
        return _("MSRP") if self.price_basis == "msrp" else _("MAP")

    def _int_prices_are_msrp(self):
        """True when every product is priced at its MSRP, so Your price would repeat that column."""
        self.ensure_one()
        currency = self.currency_id
        for line in self._int_product_lines():
            price = line.unit_price or 0.0
            msrp = line.msrp_price or 0.0
            if currency:
                if currency.compare_amounts(price, msrp) != 0:
                    return False
            elif price != msrp:
                return False
        return True

    # Lookups. The domain is built from the user before any sudo().

    @api.model
    def _int_domain(self, user, company):
        commercial = user.partner_id.commercial_partner_id
        return [("partner_id", "=", commercial.id), ("company_id", "=", company.id)]

    @api.model
    def _int_for_user(self, user, company, quote_id=None):
        if not user or user._is_public() or not company:
            return self.browse()
        if user.share and not user.int_portal_can("create_quotes"):
            return self.browse()
        domain = self._int_domain(user, company)
        if quote_id not in (None, False, ""):
            try:
                domain.append(("id", "=", int(quote_id)))
            except (TypeError, ValueError):
                return self.browse()
        return self.sudo().search(domain)

    def _int_visible_to(self, user, company):
        self.ensure_one()
        if not user or user._is_public() or not company or self.company_id != company:
            return False
        if user.has_group("base.group_user"):
            return True
        return self.partner_id == user.partner_id.commercial_partner_id

    @api.model
    def _int_check_editor(self, user):
        if not user or user._is_public() or not user.int_portal_can("create_quotes"):
            raise UserError(_("You cannot change customer quotes."))

    @api.model
    def _int_next_name(self, commercial):
        numbers = []
        for name in self.sudo().search([("partner_id", "=", commercial.id)]).mapped("name"):
            match = _NAME_RE.match(name or "")
            if match:
                numbers.append(int(match.group(1)))
        return "Q%04d" % (max(numbers, default=0) + 1)

    @api.model
    def _int_customer_addresses(self, commercial):
        return commercial.child_ids.filtered(lambda partner: partner.int_address_category == "customer")

    @api.model
    def _int_customer_address(self, commercial, address_id):
        try:
            address_id = int(address_id)
        except (TypeError, ValueError):
            return self.env["res.partner"]
        return self._int_customer_addresses(commercial).filtered(lambda partner: partner.id == address_id)[:1]

    @api.model
    def _int_create(self, user, company, customer_name, email=None, phone=None, basis=None, discount=None):
        """A new quote at ``basis`` (MAP, MSRP, or Discount), else the company default.

        Discount uses ``discount`` when given, else the percent from Quote Settings.
        Start Quote sends neither, so a quote opens at the Quote Settings default and
        the price is changed in the editor's settings bar (SPEC decision 67).
        """
        self._int_check_editor(user)
        name = _int_clean_text(customer_name, MAX_NAME)
        if not name:
            raise UserError(_("Enter the customer's name."))
        commercial = user.partner_id.commercial_partner_id
        if basis not in QUOTE_BASES:
            basis = commercial.int_quote_price_basis if commercial.int_quote_price_basis in QUOTE_BASES else "map"
        percent = 0.0
        if basis == "discount":
            typed = discount not in (None, "") and str(discount).strip() != ""
            percent = int_clean_percent(discount if typed else commercial.int_quote_discount)
        return self.sudo().create({
            "name": self._int_next_name(commercial),
            "partner_id": commercial.id,
            "user_id": user.id,
            "company_id": company.id,
            "currency_id": company.currency_id.id,
            "customer_name": name,
            "customer_email": _int_clean_text(email, MAX_NAME),
            "customer_phone": _int_clean_text(phone, 40),
            "price_basis": basis,
            "discount_percent": percent,
        })

    def _int_discount_input(self):
        """The % off MSRP box: this quote's percent, else the Quote Settings default."""
        self.ensure_one()
        percent = self.discount_percent
        if not percent and self.price_basis != "discount":
            percent = self.sudo().partner_id.int_quote_discount
        return int_percent_text(percent or 0.0)

    def _int_has_amount(self, amount):
        self.ensure_one()
        currency = self.currency_id or self.company_id.currency_id
        if not currency:
            return (amount or 0.0) > 0
        return currency.compare_amounts(amount or 0.0, 0.0) > 0

    def _int_customer_price(self, product, basis=None, percent=None):
        """(price the customer pays, True when MAP was missing and MSRP was used).

        ``basis`` is MAP, MSRP, or Discount; the quote's own basis when not given.
        Discount is ``percent`` off MSRP, else the quote's own percent.
        """
        self.ensure_one()
        basis = basis or self.price_basis
        template = product.sudo().product_tmpl_id
        msrp = template.list_price or 0.0
        if "map_price" in template._fields:
            map_amount = template.map_price or 0.0
        else:
            map_amount = 0.0
        missing = basis == "map" and not self._int_has_amount(map_amount)
        if basis == "discount":
            off = self.discount_percent if percent is None else percent
            raw = msrp * (1.0 - (off or 0.0) / 100.0)
            currency = self.currency_id or self.company_id.currency_id
            return (currency.round(raw) if currency else raw), False
        if basis == "msrp" or missing:
            return msrp, missing
        return map_amount, False

    def _int_wholesale(self, product, quantity):
        """What this dealer pays. Never send this to the customer's quote."""
        self.ensure_one()
        product = product.sudo()
        partner = self.partner_id.sudo().with_company(self.company_id)
        pricelist = partner.property_product_pricelist
        qty = quantity or 1.0
        if not pricelist:
            return product.product_tmpl_id.list_price or 0.0
        kwargs = {
            "quantity": qty,
            "currency": self.currency_id or self.company_id.currency_id,
        }
        if "uom_id" in product._fields and product.uom_id:
            kwargs["uom"] = product.uom_id
        return pricelist._get_product_price(product, **kwargs)

    def _int_product_choice(self, product):
        self.ensure_one()
        price, missing = self._int_customer_price(product)
        choice = {
            "id": product.id,
            "name": product.sudo().with_context(display_default_code=False).display_name,
            "sku": product.sudo().default_code or "",
            "price": price,
            "msrp": product.sudo().product_tmpl_id.list_price or 0.0,
            "map_missing": missing,
        }
        return {key: choice[key] for key in CUSTOMER_PRICE_KEYS}

    @api.model
    def _int_find_products(self, company, term, website=None):
        """Products the quote search lists. With no search term, the first products by name,
        so the list opens as soon as the search box is clicked; typing filters it."""
        term = " ".join(str(term or "").split())[:60]
        if not company:
            return self.env["product.product"]
        domain = [("sale_ok", "=", True), ("company_id", "in", [company.id, False])]
        if term:
            domain += ["|", ("name", "ilike", term), ("default_code", "ilike", term)]
            limit, shown = 30, 8
        else:
            limit, shown = 60, 20
        candidates = self.env["product.product"].sudo().search(domain, limit=limit, order="name, id")
        SaleOrder = self.env["sale.order"]
        return candidates.filtered(
            lambda product: SaleOrder._int_product_on_website(product, website)
        )[:shown]

    def _int_sellable_product(self, product_id, website):
        self.ensure_one()
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            raise UserError(_("That product is not available.")) from None
        product = self.env["product.product"].sudo().browse(product_id).exists()
        if not product or not self.env["sale.order"]._int_product_on_website(product, website):
            raise UserError(_("That product is not available."))
        if product.company_id and product.company_id != self.company_id:
            raise UserError(_("That product is not available."))
        return product

    def _int_add_product(self, product):
        self.ensure_one()
        existing = self.line_ids.filtered(
            lambda line: line.line_type == "product" and line.product_id == product
        )[:1]
        if existing:
            existing.quantity += 1
            return existing
        price, _missing = self._int_customer_price(product)
        return self.env["int.dealer.quote.line"].sudo().create({
            "quote_id": self.id,
            "line_type": "product",
            "product_id": product.id,
            "name": product.sudo().with_context(display_default_code=False).display_name,
            "quantity": 1,
            "unit_price": price,
            "sequence": self._int_next_sequence(),
        })

    def _int_add_custom(self, description, quantity, price, taxable=False, tax_percent=0.0):
        self.ensure_one()
        description = _int_clean_text(description, 240)
        if not description:
            raise UserError(_("Describe the labor or other charge."))
        qty = _int_clean_number(quantity, default=1.0, highest=MAX_QTY)
        if qty <= 0:
            qty = 1.0
        return self.env["int.dealer.quote.line"].sudo().create({
            "quote_id": self.id,
            "line_type": "custom",
            "name": description,
            "quantity": qty,
            "unit_price": _int_clean_number(price),
            "price_manual": True,
            "taxable": bool(taxable),
            "tax_percent": _int_clean_number(tax_percent, highest=100.0) if taxable else 0.0,
            "sequence": self._int_next_sequence(),
        })

    def _int_next_sequence(self):
        self.ensure_one()
        sequences = self.line_ids.mapped("sequence")
        return (max(sequences) if sequences else 0) + 10

    def _int_apply(self, user, post, website=None):
        """Save the editor. Checks the product before any write.

        The basis is set first. A posted price that matches the new basis (the page
        swaps prices live when MAP/MSRP is switched) or still matches the old one
        stays automatic, and is repriced to the new basis. A typed price stays.
        """
        self.ensure_one()
        self._int_check_editor(user)
        if not self._int_visible_to(user, self.company_id):
            raise UserError(_("This quote is not on your account."))
        product = self.env["product.product"]
        if post.get("add_product"):
            product = self._int_sellable_product(post.get("product_id"), website)
        custom = None
        if post.get("intent") == "custom":
            description = _int_clean_text(post.get("custom_description"), 240)
            if not description:
                raise UserError(_("Describe the labor or other charge."))
            taxable = post.get("custom_taxable") in ("1", "on", "true")
            custom = (
                description, post.get("custom_quantity"), post.get("custom_price"),
                taxable, post.get("custom_tax_percent"),
            )
        basis = post.get("price_basis") or self.price_basis
        if basis not in QUOTE_BASES:
            raise UserError(_("Choose MAP, MSRP, or a discount."))

        quote = self.sudo()
        values = {}
        if "customer_name" in post:
            customer_name = _int_clean_text(post.get("customer_name"), MAX_NAME)
            if customer_name:
                values["customer_name"] = customer_name
        if "customer_email" in post:
            values["customer_email"] = _int_clean_text(post.get("customer_email"), MAX_NAME)
        if "customer_phone" in post:
            values["customer_phone"] = _int_clean_text(post.get("customer_phone"), 40)
        if "notes" in post:
            values["notes"] = _int_clean_notes(post.get("notes"), MAX_NOTES)
        if "internal_memo" in post:
            values["internal_memo"] = _int_clean_notes(post.get("internal_memo"), MAX_NOTES)
        if "customer_address_id" in post:
            values["customer_address_id"] = self._int_customer_address(
                quote.partner_id, post.get("customer_address_id"),
            ).id
        if values:
            quote.write(values)
        valid_until = _int_clean_date(post.get("valid_until")) if "valid_until" in post else False
        if valid_until:
            quote.valid_until = valid_until
        old_basis = quote.price_basis
        old_percent = quote.discount_percent
        if basis != old_basis:
            quote.price_basis = basis
        if basis == "discount":
            typed = str(post.get("quote_discount") or "").strip()
            if typed:
                quote.discount_percent = int_clean_percent(typed)
            elif old_basis != "discount" and not quote.discount_percent:
                quote.discount_percent = int_clean_percent(quote.partner_id.int_quote_discount)
        quote._int_apply_lines(post, old_basis, old_percent)
        if basis != old_basis or (basis == "discount" and quote.discount_percent != old_percent):
            quote.line_ids.filtered(
                lambda line: line.line_type == "product" and not line.price_manual
            )._int_set_customer_price()
        if product:
            quote._int_add_product(product)
        if custom:
            quote._int_add_custom(*custom)
        return quote

    def _int_apply_lines(self, post, old_basis=None, old_percent=None):
        for line in list(self.line_ids):
            # The page posts remove_<id> as 1 or 0; an older form posted a checkbox ("on").
            if post.get("remove_%s" % line.id) not in (None, "", "0"):
                line.unlink()
                continue
            qty_key = "qty_%s" % line.id
            if qty_key in post:
                qty = _int_clean_number(post.get(qty_key), default=line.quantity, highest=MAX_QTY)
                if qty <= 0:
                    line.unlink()
                    continue
                line.quantity = qty
            price_key = "price_%s" % line.id
            if price_key in post:
                line._int_update_price(post.get(price_key), old_basis, old_percent)
            if line.line_type != "custom":
                continue
            flag_key = "taxable_%s" % line.id
            if flag_key in post:
                line.taxable = post.get(flag_key) in ("1", "on", "true")
            rate_key = "tax_%s" % line.id
            if rate_key in post:
                line.tax_percent = _int_clean_number(post.get(rate_key), highest=100.0)


class IntDealerQuoteLine(models.Model):
    _name = "int.dealer.quote.line"
    _description = "Customer quote line"
    _order = "sequence, id"

    quote_id = fields.Many2one(
        "int.dealer.quote", required=True, index=True, ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    line_type = fields.Selection(
        [("product", "Product"), ("custom", "Labor or other")],
        required=True,
        default="product",
    )
    product_id = fields.Many2one("product.product", ondelete="restrict")
    name = fields.Char(required=True)
    quantity = fields.Float(default=1.0, digits="Product Unit")
    unit_price = fields.Monetary(string="Customer price")
    price_manual = fields.Boolean(
        string="Price edited",
        help="Set when the dealer types a price, so a MAP/MSRP change does not overwrite it.",
    )
    currency_id = fields.Many2one(related="quote_id.currency_id", store=True)
    price_subtotal = fields.Monetary(compute="_compute_price_subtotal")
    map_price = fields.Monetary(compute="_compute_reference")
    msrp_price = fields.Monetary(compute="_compute_reference")
    dealer_cost = fields.Monetary(
        compute="_compute_reference",
        help="What the dealer pays. Shown on the quote screen only.",
    )
    map_missing = fields.Boolean(compute="_compute_price_flags")
    below_map = fields.Boolean(compute="_compute_price_flags")
    savings_amount = fields.Monetary(compute="_compute_savings_amount", string="Savings vs MSRP")
    taxable = fields.Boolean(string="Taxable")
    tax_percent = fields.Float(string="Tax %")
    tax_amount = fields.Monetary(compute="_compute_tax_amount", string="Tax")

    @api.depends("unit_price", "quantity")
    def _compute_price_subtotal(self):
        for line in self:
            line.price_subtotal = (line.unit_price or 0.0) * (line.quantity or 0.0)

    @api.depends("line_type", "taxable", "tax_percent", "unit_price", "quantity", "quote_id.currency_id")
    def _compute_tax_amount(self):
        for line in self:
            if line.line_type != "custom" or not line.taxable:
                line.tax_amount = 0.0
                continue
            amount = (line.unit_price or 0.0) * (line.quantity or 0.0) * (line.tax_percent or 0.0) / 100.0
            currency = line.quote_id.currency_id
            line.tax_amount = currency.round(amount) if currency else amount

    @api.depends(
        "line_type", "unit_price", "msrp_price", "map_price",
        "quote_id.price_basis", "quote_id.currency_id",
    )
    def _compute_savings_amount(self):
        for line in self:
            line.savings_amount = (
                (line.msrp_price or 0.0) - (line.unit_price or 0.0) if line._int_show_savings() else 0.0
            )

    def _int_show_savings(self):
        """True when this MAP price is below MSRP, so the customer can see the difference."""
        self.ensure_one()
        quote = self.quote_id
        if self.line_type != "product" or not quote or quote.price_basis != "map":
            return False
        currency = quote.currency_id
        if not currency:
            return (self.map_price or 0.0) > 0 and (self.msrp_price or 0.0) > (self.unit_price or 0.0)
        if currency.compare_amounts(self.map_price or 0.0, 0.0) <= 0:
            return False
        return currency.compare_amounts(self.msrp_price or 0.0, self.unit_price or 0.0) > 0

    def _int_tax_label(self):
        """Such as 'Taxable · 8.25%'. Printed as a string so the percent sign stays out of QWeb."""
        self.ensure_one()
        if self.line_type != "custom" or not self.taxable:
            return ""
        shown = f"{self.tax_percent or 0.0:.2f}".rstrip("0").rstrip(".")
        return f"Taxable · {shown}%"

    @api.depends(
        "line_type", "product_id", "quantity",
        "quote_id.partner_id", "quote_id.company_id", "quote_id.currency_id",
    )
    def _compute_reference(self):
        for line in self:
            product = line.product_id
            if line.line_type != "product" or not product or not line.quote_id:
                line.map_price = 0.0
                line.msrp_price = 0.0
                line.dealer_cost = 0.0
                continue
            template = product.sudo().product_tmpl_id
            line.msrp_price = template.list_price or 0.0
            if "map_price" in template._fields:
                line.map_price = template.map_price or 0.0
            else:
                line.map_price = 0.0
            line.dealer_cost = line.quote_id._int_wholesale(product, line.quantity)

    @api.depends("line_type", "unit_price", "map_price", "quote_id.price_basis", "quote_id.currency_id")
    def _compute_price_flags(self):
        for line in self:
            quote = line.quote_id
            currency = quote.currency_id
            has_map = bool(currency and currency.compare_amounts(line.map_price or 0.0, 0.0) > 0)
            line.map_missing = line.line_type == "product" and quote.price_basis == "map" and not has_map
            line.below_map = (
                line.line_type == "product"
                and has_map
                and currency.compare_amounts(line.unit_price or 0.0, line.map_price) < 0
            )

    @api.constrains("line_type", "product_id", "name")
    def _check_line(self):
        for line in self:
            if line.line_type == "product" and not line.product_id:
                raise ValidationError(_("A product line needs a product."))
            if line.line_type == "custom" and not line.name:
                raise ValidationError(_("Describe the labor or other charge."))

    def _int_set_customer_price(self):
        for line in self:
            if line.line_type != "product" or line.price_manual or not line.product_id:
                continue
            price, _missing = line.quote_id._int_customer_price(line.product_id)
            line.unit_price = price

    def _int_update_price(self, raw, old_basis=None, old_percent=None):
        self.ensure_one()
        price = _int_clean_number(raw)
        if self.line_type != "product" or not self.product_id:
            self.unit_price = price
            self.price_manual = True
            return
        quote = self.quote_id
        currency = quote.currency_id

        def matches(basis, percent=None):
            expected, _missing = quote._int_customer_price(self.product_id, basis, percent)
            return currency.compare_amounts(price, expected) == 0 if currency else price == expected

        was_automatic = not self.price_manual
        self.unit_price = price
        # A price still at the old MAP / MSRP / percent was not typed: it follows the new one.
        changed = bool(old_basis) and (
            old_basis != quote.price_basis
            or (old_percent is not None and old_percent != quote.discount_percent)
        )
        stale = changed and was_automatic and matches(old_basis, old_percent)
        self.price_manual = not (matches(quote.price_basis) or stale)

    def _int_margin_percent(self):
        self.ensure_one()
        if self.line_type != "product" or not self.unit_price:
            return 0.0
        return (self.unit_price - self.dealer_cost) / self.unit_price * 100.0

    def _int_margin_label(self):
        """Whole-number margin, such as 33%. The template prints this string.

        A percent sign inside a QWeb expression is compiled as a format string,
        so the page cannot format the number itself.
        """
        self.ensure_one()
        return f"{round(self._int_margin_percent())}%"

    def _int_subtotal(self):
        self.ensure_one()
        return self.unit_price * self.quantity
