from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.tools import html2plaintext

# The business address is the lead's own address. Odoo copies it to the contact on conversion.
ADDRESS_FIELDS = ("street", "street2", "city", "zip", "state_id", "country_id")
# The parts that count as "has an address"; a country alone (from geoip or signup) doesn't.
ADDRESS_PARTS = ("street", "street2", "city", "zip", "state_id")
# The 50 states and DC: the State dropdowns on the dealer application list only these.
US_STATE_CODES = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
    "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
    "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
]
# A list, not a string, so the website editor uses it to fill the dropdown.
US_STATE_DOMAIN = [("country_id.code", "=", "US"), ("code", "in", US_STATE_CODES)]
BILLING_FIELDS = (
    "int_billing_street",
    "int_billing_street2",
    "int_billing_city",
    "int_billing_state_id",
    "int_billing_zip",
    "int_billing_country_id",
)
SOCIAL_FIELDS = ("int_facebook", "int_instagram", "int_tiktok", "int_linkedin")
# Fields the website editor may put on the dealer application (data/website_form_fields.xml).
APPLICATION_FORM_FIELDS = [
    "street",
    "street2",
    "city",
    "zip",
    "country_id",
    "website",
    "int_state_id",
    "int_billing_different",
    "int_billing_street",
    "int_billing_street2",
    "int_billing_city",
    "int_billing_state_id",
    "int_billing_zip",
    "int_billing_country_id",
    *SOCIAL_FIELDS,
]


class CrmLead(models.Model):
    _inherit = "crm.lead"

    # Website form only: a US-state dropdown, moved to the lead's own State on submit. Odoo's
    # State can't go on the form: the editor would list every state in the world, and
    # website_crm fills it from the visitor's location.
    int_state_id = fields.Many2one(
        "res.country.state",
        string="Application State",
        domain=US_STATE_DOMAIN,
        help="The State dropdown on the dealer application. Saved into the lead's State.",
    )
    int_billing_different = fields.Boolean(string="Billing Address Is Different")
    int_billing_street = fields.Char(string="Billing Street")
    int_billing_street2 = fields.Char(string="Billing Street 2")
    int_billing_city = fields.Char(string="Billing City")
    int_billing_state_id = fields.Many2one(
        "res.country.state",
        string="Billing State",
        domain=US_STATE_DOMAIN,
    )
    int_billing_zip = fields.Char(string="Billing ZIP")
    int_billing_country_id = fields.Many2one("res.country", string="Billing Country")
    int_facebook = fields.Char(string="Facebook")
    int_instagram = fields.Char(string="Instagram")
    int_tiktok = fields.Char(string="TikTok")
    int_linkedin = fields.Char(string="LinkedIn")

    # Website form

    def website_form_input_filter(self, request, values):
        values = super().website_form_input_filter(request, values)
        return self._int_application_values(values)

    @api.model
    def _int_application_values(self, values):
        """Tidy the dealer application before the lead is created: drop billing fields left
        filled after unticking the box, put the State dropdown on the lead's State, and set
        the country to the US (the only states offered)."""
        # Only the dealer application has the State dropdown; the contact form makes leads too.
        if "int_state_id" in values:
            values["int_is_dealer_application"] = True
            # "Dealer Application - Prairie Mobile RV Service", so leads are told apart in lists.
            company = " ".join((values.get("partner_name") or "").split())
            base = (values.get("name") or "").strip() or self.env._("Dealer Application")
            if company and company.lower() not in base.lower():
                values["name"] = f"{base} - {company}"
            else:
                values["name"] = base
        if not values.get("int_billing_different"):
            for name in BILLING_FIELDS + ("int_billing_different",):
                values.pop(name, None)
        for name in SOCIAL_FIELDS:
            if name in values:
                values[name] = (values[name] or "").strip() or False
        us = self.env.ref("base.us", raise_if_not_found=False)
        state = self._int_us_state(values.pop("int_state_id", False))
        if state:
            values["state_id"] = state.id
        if us and (state or (not values.get("country_id") and any(
            values.get(name) for name in ("street", "street2", "city", "zip")
        ))):
            values["country_id"] = us.id
        if values.get("int_billing_different"):
            billing_state = self._int_us_state(values.get("int_billing_state_id"))
            values["int_billing_state_id"] = billing_state.id
            if us and (billing_state or not values.get("int_billing_country_id")):
                values["int_billing_country_id"] = us.id
        return values

    @api.model
    def _int_us_state(self, state_id):
        """The US state with this id, or nothing for any other id (the form posts a plain number)."""
        if not state_id:
            return self.env["res.country.state"]
        try:
            state_id = int(state_id)
        except (TypeError, ValueError):
            return self.env["res.country.state"]
        return self.env["res.country.state"].sudo().search([("id", "=", state_id)] + US_STATE_DOMAIN, limit=1)

    def _int_notify_application(self, extras=None):
        """Email the same people the new-lead notice goes to, with what was submitted.

        The automatic notice only says a lead was created. This replaces it for a
        dealer application (the form turns that one off) and stays on the lead.
        """
        self.ensure_one()
        who = self.partner_name or self.contact_name or self.email_from or self.name
        subtype = self._creation_subtype()
        self.sudo().message_post(
            body=self._int_application_notice(extras),
            subject=self.env._("Dealer application: %s", who),
            subtype_id=subtype.id if subtype else False,
            message_type="notification",
        )

    def _int_application_notice(self, extras=None):
        """The application, as a short table for the notification and the chatter."""
        self.ensure_one()
        rows = []

        def add(label, value):
            text = self._int_notice_text(value)
            if text:
                rows.append((label, text))

        add(self.env._("Company"), self.partner_name)
        add(self.env._("Contact"), self.contact_name)
        add(self.env._("Email"), self.email_from)
        add(self.env._("Phone"), self.phone)
        add(self.env._("Website"), self.website)
        add(self.env._("Business address"), self._int_notice_address(
            self.street, self.street2, self.city, self.state_id, self.zip, self.country_id,
        ))
        if self.int_billing_different:
            add(self.env._("Billing address"), self._int_notice_address(
                self.int_billing_street, self.int_billing_street2, self.int_billing_city,
                self.int_billing_state_id, self.int_billing_zip, self.int_billing_country_id,
            ))
        for name, label in (
            ("x_studio_industry", self.env._("Industry")),
            ("x_industry", self.env._("Industry")),
            ("x_studio_type_of_business", self.env._("Type of business")),
            ("x_studio_business_license_number", self.env._("Business license number")),
            ("x_studio_resale_certificate_number", self.env._("Resale certificate number")),
        ):
            add(label, self._int_notice_field(name))
        for name, label in (
            ("int_facebook", self.env._("Facebook")),
            ("int_instagram", self.env._("Instagram")),
            ("int_tiktok", self.env._("TikTok")),
            ("int_linkedin", self.env._("LinkedIn")),
        ):
            add(label, self[name])
        add(self.env._("Tax exempt"), self.env._("Yes") if self.x_is_tax_exempt else self.env._("No"))
        if self.x_is_tax_exempt:
            add(self.env._("Tax exemption reason"), self._int_tax_exemption_reason_label())
        files = []
        for document in self.int_document_ids:
            label = document.label_id.name or ""
            filename = document.name or ""
            files.append(f"{label}: {filename}" if label else filename)
        add(self.env._("Files"), "\n".join(name for name in files if name))
        add(self.env._("Comments"), html2plaintext(self.description or ""))
        seen = {label.strip().lower() for label, _value in rows}
        for label, value in extras or []:
            if str(label).strip().lower() in seen:
                continue
            add(label, value)
        rendered = []
        for label, value in rows:
            lines = Markup("<br/>").join(escape(line) for line in value.splitlines())
            rendered.append(Markup(
                '<tr><td style="padding:2px 16px 2px 0;vertical-align:top"><strong>%s</strong></td><td>%s</td></tr>'
            ) % (label, lines))
        return Markup("<p>%s</p><table>%s</table>") % (
            self.env._("A dealer application was submitted."),
            Markup("").join(rendered),
        )

    def _int_notice_text(self, value):
        if value in (None, False):
            return ""
        return str(value).strip()

    def _int_notice_address(self, street, street2, city, state, zip_code, country):
        city_line = " ".join(part for part in (
            city or "",
            state.display_name if state else "",
            zip_code or "",
        ) if part)
        return ", ".join(part for part in (
            street, street2, city_line, country.display_name if country else "",
        ) if part)

    def _int_notice_field(self, name):
        """A Studio or plain field's readable value, or nothing when this database has no such field."""
        if name not in self._fields or not self[name]:
            return ""
        field = self._fields[name]
        value = self[name]
        if field.type == "many2one":
            return value.display_name
        if field.type in ("many2many", "one2many"):
            return ", ".join(value.mapped("display_name"))
        if field.type == "selection":
            return dict(field._description_selection(self.env)).get(value) or ""
        if field.type == "boolean":
            return self.env._("Yes") if value else ""
        if field.type == "html":
            return html2plaintext(value)
        return value

    # Contact

    def _int_fill_dealer_contact(self, partner):
        """Put the application's addresses on the dealer's company contact without overwriting.

        The business address is written only when the contact has none (all fields or none,
        like Odoo's own sync). A billing address that differs becomes an Invoice address.
        """
        self.ensure_one()
        commercial = partner.commercial_partner_id.sudo()
        if not commercial:
            return
        if any(self[name] for name in ADDRESS_PARTS) and not any(commercial[name] for name in ADDRESS_PARTS):
            values = {name: self[name].id if self._fields[name].type == "many2one" else self[name] for name in ADDRESS_FIELDS}
            if not values["country_id"]:
                values.pop("country_id")
            commercial.write(values)
        self._int_add_billing_address(commercial)

    def _int_add_billing_address(self, commercial):
        """An Invoice address under ``commercial`` from the application's billing address."""
        self.ensure_one()
        if not self.int_billing_different or not (self.int_billing_street or self.int_billing_city):
            return self.env["res.partner"]
        street = (self.int_billing_street or "").strip().lower()
        zip_code = (self.int_billing_zip or "").strip()
        existing = commercial.child_ids.filtered(
            lambda child: child.type == "invoice"
            and (child.street or "").strip().lower() == street
            and (child.zip or "").strip() == zip_code
        )
        if existing:
            return existing[:1]
        billing = self.env["res.partner"].sudo().create({
            "parent_id": commercial.id,
            "type": "invoice",
            "street": self.int_billing_street,
            "street2": self.int_billing_street2,
            "city": self.int_billing_city,
            "state_id": self.int_billing_state_id.id,
            "zip": self.int_billing_zip,
            "country_id": (self.int_billing_country_id or self.country_id).id,
            "company_id": commercial.company_id.id,
        })
        self._int_document_log(self.env._(
            "Added the billing address from the application to %(name)s as an Invoice address.",
            name=commercial.display_name,
        ))
        return billing

    def _int_address_snapshot(self):
        return {lead.id: {name: lead[name] for name in ADDRESS_FIELDS} for lead in self}

    def _int_restore_address(self, snapshot):
        """Linking a contact replaces the lead's address with the contact's (Odoo syncs all or
        none). Keep what the dealer typed on the lead instead."""
        for lead in self:
            before = snapshot.get(lead.id)
            if not before or not any(before[name] for name in ADDRESS_PARTS):
                continue
            if any(lead[name] != before[name] for name in ADDRESS_FIELDS):
                lead.write({name: value.id if isinstance(value, models.BaseModel) else value for name, value in before.items()})

    def _int_link_account_partner(self, partner):
        """Fill the dealer's contact from the application, then link it, keeping the lead's address."""
        self.ensure_one()
        self._int_fill_dealer_contact(partner)
        if self.partner_id == partner:
            return False
        snapshot = self._int_address_snapshot()
        self.partner_id = partner
        self._int_restore_address(snapshot)
        return True

    def _create_customer(self, with_parent=None):
        # Odoo copies the business address; add the billing address under the new company.
        partner = super()._create_customer(with_parent=with_parent)
        self._int_add_billing_address(partner.commercial_partner_id)
        commercial = partner.commercial_partner_id
        if (
            commercial
            and partner.type not in ("invoice", "delivery", "other", "private")
            and not commercial._int_is_public_partner()
            and not commercial._int_is_wholesale_contact()
        ):
            commercial._int_link_tags(["Retail"])
        return partner

    def _handle_partner_assignment(self, force_partner_id=False, create_missing=True, with_parent=None):
        # Converting onto an existing customer: fill it from the application without overwriting.
        if not force_partner_id:
            return super()._handle_partner_assignment(force_partner_id, create_missing, with_parent)
        partner = self.env["res.partner"].browse(force_partner_id)
        snapshot = self._int_address_snapshot()
        for lead in self:
            lead._int_fill_dealer_contact(partner)
        res = super()._handle_partner_assignment(force_partner_id, create_missing, with_parent)
        self._int_restore_address(snapshot)
        return res
