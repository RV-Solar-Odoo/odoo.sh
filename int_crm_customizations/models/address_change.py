from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

# The business address on file (SPEC decision 75). Odoo copies a contact's address up to its
# company and to the company's other contacts, so for a dealer these are locked on the
# company and on every contact under it that shares its address.
INT_LOCKED_ADDRESS_FIELDS = ("street", "street2", "zip", "city", "state_id", "country_id")
INT_ADDRESS_LOCKED_MESSAGE = (
    "Your business address is on file with us and can't be changed here. "
    "Use Request an Address Change in My Portal and we'll update it."
)
INT_ADDRESS_TEXT_LIMIT = 120


def _int_clean(value):
    return " ".join((value or "").split())


class ResPartner(models.Model):
    _inherit = "res.partner"

    int_address_request_ids = fields.One2many(
        "int.address.change.request", "partner_id", string="Address Change Requests",
        groups="sales_team.group_sale_salesman",
    )
    int_address_request_pending_id = fields.Many2one(
        "int.address.change.request", string="Address Change Waiting",
        compute="_compute_int_address_request_pending_id",
        groups="sales_team.group_sale_salesman",
    )

    def _compute_int_address_request_pending_id(self):
        Request = self.env["int.address.change.request"]
        for partner in self:
            commercial = partner.commercial_partner_id
            partner.int_address_request_pending_id = commercial.id and Request.search([
                ("partner_id", "=", commercial.id), ("status", "=", "pending"),
            ], order="id desc", limit=1)

    def _int_address_locked(self):
        """True when this is a dealer's address on file: the dealer's company contact, or a
        contact under it that shares its address (type Contact). Delivery, billing and other
        addresses stay editable."""
        self.ensure_one()
        partner = self.sudo()
        commercial = partner.commercial_partner_id
        if partner != commercial and not (partner.type == "contact" and partner.parent_id):
            return False
        # Nothing complete on file yet: let them fill it in (checkout asks for it).
        if not (commercial.street and commercial.city and commercial.country_id):
            return False
        website = getattr(request, "website", None) if request else None
        website = website or self.env["website"].sudo().get_current_website()
        if not website:
            return False
        return bool(self.env["product.template"].sudo()._int_is_dealer_contact(commercial, website))

    def _int_address_changes(self, vals):
        """The locked address fields ``vals`` would actually change on this partner."""
        self.ensure_one()
        changed = []
        for fname in INT_LOCKED_ADDRESS_FIELDS:
            if fname not in vals:
                continue
            new = vals[fname]
            if self._fields[fname].type == "many2one":
                new = getattr(new, "id", new) or False
                if (self[fname].id or False) != (int(new) if new else False):
                    changed.append(fname)
            elif _int_clean(self[fname]) != _int_clean(new):
                changed.append(fname)
        if self.is_company and self == self.commercial_partner_id:
            if "name" in vals and _int_clean(self.name) != _int_clean(vals["name"]):
                changed.append("name")
        return changed

    def write(self, vals):
        # Portal logins (and portal code running sudo as them) can't change a dealer's address
        # on file. Staff can, and Apply New Address does.
        if self.env.user.share and not self.env.context.get("int_address_unlocked"):
            for partner in self:
                if partner._int_address_changes(vals) and partner._int_address_locked():
                    raise UserError(_(INT_ADDRESS_LOCKED_MESSAGE))
        return super().write(vals)

    def action_int_review_address_request(self):
        self.ensure_one()
        pending = self.int_address_request_pending_id
        if not pending:
            return False
        return pending.action_int_open()


class IntAddressChangeRequest(models.Model):
    """A dealer's request to change the business address on file. Staff apply or decline it."""

    _name = "int.address.change.request"
    _description = "Address Change Request"
    _order = "id desc"
    _rec_name = "partner_id"

    partner_id = fields.Many2one(
        "res.partner", string="Company", required=True, index=True, ondelete="cascade", readonly=True,
    )
    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, default=lambda self: self.env.company,
    )
    requested_by_id = fields.Many2one("res.users", string="Requested By", readonly=True)
    status = fields.Selection(
        [
            ("pending", "Waiting for Review"),
            ("applied", "Applied"),
            ("declined", "Declined"),
            ("replaced", "Replaced by a Newer Request"),
        ],
        default="pending", required=True, readonly=True,
    )
    street = fields.Char(string="Street and Number")
    street2 = fields.Char(string="Apartment, Suite, etc.")
    city = fields.Char()
    zip = fields.Char(string="ZIP")
    state_id = fields.Many2one("res.country.state", string="State", domain="[('country_id', '=?', country_id)]")
    country_id = fields.Many2one("res.country", string="Country")
    note = fields.Text(string="Dealer's Note", readonly=True)
    old_address = fields.Text(string="Address on File When Requested", readonly=True)
    new_address = fields.Text(string="Requested Address", compute="_compute_new_address")
    decline_reason = fields.Text(
        string="Reason for Declining", help="Sent to the dealer when you click Decline.",
    )
    reviewed_by_id = fields.Many2one("res.users", string="Reviewed By", readonly=True)
    reviewed_on = fields.Datetime(readonly=True)
    activity_id = fields.Many2one("mail.activity", string="To-do", readonly=True, ondelete="set null")

    @api.depends("street", "street2", "city", "zip", "state_id", "country_id")
    def _compute_new_address(self):
        for record in self:
            record.new_address = record._int_format(record._int_address_values())

    def _int_address_values(self):
        self.ensure_one()
        return {
            "street": self.street or False,
            "street2": self.street2 or False,
            "city": self.city or False,
            "zip": self.zip or False,
            "state_id": self.state_id.id or False,
            "country_id": self.country_id.id or False,
        }

    @api.model
    def _int_format(self, values):
        return self.env["res.partner"].new(values)._display_address(without_company=True).strip()

    # Dealer side

    @api.model
    def _int_submit(self, user, company, values, note=""):
        """Record ``user``'s request for their company's address. The address on file is not
        touched. Returns the request; raises UserError with a message for the form."""
        commercial = user.partner_id.commercial_partner_id.sudo()
        if user._is_public() or not user.share or not user.int_portal_can("manage_addresses"):
            raise UserError(_("Only the account owner or a buyer can ask to change the address."))
        if not commercial._int_address_locked():
            raise UserError(_("Your address can be changed in My Portal → Addresses."))
        clean = {key: _int_clean(values.get(key))[:INT_ADDRESS_TEXT_LIMIT] for key in ("street", "street2", "city", "zip")}
        country = self.env["res.country"].sudo().browse(int(values.get("country_id") or 0)).exists()
        state = self.env["res.country.state"].sudo().browse(int(values.get("state_id") or 0)).exists()
        if not (clean["street"] and clean["city"] and clean["zip"] and country):
            raise UserError(_("Fill in the street, city, ZIP and country."))
        if state and state.country_id != country:
            raise UserError(_("Choose a state in %(country)s.", country=country.name))
        if country.state_ids and not state:
            raise UserError(_("Choose a state."))
        address = {**clean, "state_id": state.id or False, "country_id": country.id}
        current = {fname: commercial[fname].id if fname.endswith("_id") else (commercial[fname] or "")
                   for fname in INT_LOCKED_ADDRESS_FIELDS}
        if all(_int_clean(str(current[key] or "")) == _int_clean(str(address[key] or "")) for key in address):
            raise UserError(_("That's the address we already have on file."))

        Request = self.sudo()
        older = Request.search([("partner_id", "=", commercial.id), ("status", "=", "pending")])
        for old in older:
            old._int_close_activity(_("Replaced by a newer request."))
        older.write({"status": "replaced"})
        record = Request.create({
            **address,
            "partner_id": commercial.id,
            "company_id": company.id,
            "requested_by_id": user.id,
            "note": (note or "").strip()[:2000] or False,
            "old_address": commercial._display_address(without_company=True).strip(),
        })
        body = record._int_body(_("%(name)s asked to change the business address.", name=user.name))
        commercial.message_post(body=body, subtype_xmlid="mail.mt_note")
        lead = commercial._int_dealer_main_lead(company)
        reviewer = commercial._int_document_reviewer(company, lead)
        if reviewer:
            record.activity_id = commercial.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=reviewer.id,
                summary=_("Review address change"),
                note=body,
            )
        return record

    def _int_body(self, heading):
        self.ensure_one()
        lines = [Markup("<p>%s</p>") % heading]
        lines.append(Markup("<p><strong>%s</strong><br/>%s</p>") % (
            _("On file"), Markup("<br/>").join(escape(line) for line in (self.old_address or "").splitlines()),
        ))
        lines.append(Markup("<p><strong>%s</strong><br/>%s</p>") % (
            _("Requested"), Markup("<br/>").join(escape(line) for line in (self.new_address or "").splitlines()),
        ))
        if self.note:
            lines.append(Markup("<p><strong>%s</strong> %s</p>") % (_("Note:"), self.note))
        return Markup("").join(lines)

    # Staff side

    def _int_close_activity(self, feedback):
        for record in self:
            activity = record.activity_id.sudo()
            if activity and activity.active:
                activity.action_feedback(feedback=feedback)

    def _int_notify(self, template_xmlid):
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        for record in self:
            partner = record.requested_by_id.partner_id
            if template and partner.email:
                template.sudo().send_mail(record.id, email_values={"recipient_ids": [(6, 0, partner.ids)]})

    def _int_check_pending(self):
        if any(record.status != "pending" for record in self):
            raise UserError(_("This request has already been handled."))

    def action_int_apply(self):
        """Copy the requested address onto the company; Odoo passes it on to its contacts."""
        self._int_check_pending()
        for record in self:
            values = record._int_address_values()
            if not (values["street"] and values["city"] and values["country_id"]):
                raise UserError(_("The requested address needs a street, city and country."))
            record.partner_id.with_context(int_address_unlocked=True).write(values)
            record.write({"status": "applied", "reviewed_by_id": self.env.user.id, "reviewed_on": fields.Datetime.now()})
            record._int_close_activity(_("Address applied."))
            record.partner_id.message_post(
                body=record._int_body(_("Address change applied by %(name)s.", name=self.env.user.name)),
                subtype_xmlid="mail.mt_note",
            )
        self._int_notify("int_crm_customizations.mail_address_change_applied")
        return self._int_after_review()

    def action_int_decline(self):
        self._int_check_pending()
        for record in self:
            record.write({"status": "declined", "reviewed_by_id": self.env.user.id, "reviewed_on": fields.Datetime.now()})
            record._int_close_activity(_("Address change declined."))
            heading = _("Address change declined by %(name)s.", name=self.env.user.name)
            if record.decline_reason:
                heading = Markup("%s %s") % (heading, record.decline_reason)
            record.partner_id.message_post(body=record._int_body(heading), subtype_xmlid="mail.mt_note")
        self._int_notify("int_crm_customizations.mail_address_change_declined")
        return self._int_after_review()

    def action_int_open(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Address Change Request"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "context": {"int_review_dialog": True},
        }

    def _int_after_review(self):
        if self.env.context.get("int_review_dialog"):
            return {"type": "ir.actions.act_window_close"}
        return True

