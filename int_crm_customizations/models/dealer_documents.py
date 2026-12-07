import base64

from odoo import api, fields, models
from odoo.exceptions import AccessError

from .dealer_certificate import (
    ALLOWED_LOGOS, LABEL_CERT_TYPES, MAX_LOGO_BYTES, STATUSES, int_check_document, int_check_upload,
)

AGREEMENT_LABEL = "dealer_agreement"
# The dealer's certificate badge (spec 6.5): the worst status among current certificates, worst first.
CERT_BADGE_ORDER = ("expired", "expiring", "needs_details", "pending_review", "valid")
CERT_BADGE = [(code, label) for code in CERT_BADGE_ORDER for key, label in STATUSES if key == code]


def int_cert_badge(certificates):
    statuses = set(certificates.mapped("status"))
    return next((code for code in CERT_BADGE_ORDER if code in statuses), False)


def int_active_internal(user):
    return user if user and user.active and not user.share else user.browse()


# Numbers typed on the dealer application, kept in Studio fields on the lead (when they exist).
APPLICATION_NUMBER_FIELDS = {
    "business_license": "x_studio_business_license_number",
    "resale": "x_studio_resale_certificate_number",
}


class IntLeadDocument(models.Model):
    _inherit = "int.lead.document"

    int_replaces_id = fields.Many2one(
        "int.lead.document",
        string="Replaces",
        readonly=True,
        index=True,
        ondelete="set null",
        help="The file a dealer replaced with this one from My Portal → Documents.",
    )
    int_review_activity_id = fields.Many2one("mail.activity", readonly=True, copy=False, ondelete="set null")

    def write(self, vals):
        res = super().write(vals)
        if vals.get("reviewed"):
            self.sudo().int_review_activity_id.filtered("active").action_feedback(feedback=self.env._("Reviewed"))
        return res

    def _int_portal_replace(self, user, filename, content):
        """A dealer replaces an application file. The new one goes on the same lead, under the
        same label, unreviewed; the dealer sees it in place of the old one, and staff see both."""
        self.ensure_one()
        if not user.int_portal_can("manage_certificates"):
            raise AccessError(self.env._("You can't change documents for this account."))
        int_check_document(self.env, filename, content)
        old = self.sudo()
        lead = old.lead_id
        attachment = self.env["ir.attachment"].sudo().create({
            "name": filename,
            "raw": content,
            "res_model": "crm.lead",
            "res_id": lead.id,
        })
        new = self.sudo().with_context(int_document_no_log=True).create({
            "lead_id": lead.id,
            "label_id": old.label_id.id,
            "attachment_id": attachment.id,
            "int_replaces_id": old.id,
        })
        body = self.env._(
            "%(user)s replaced %(old)s with %(new)s under %(label)s from My Portal. The new file needs review.",
            user=user.name, old=old.name, new=new.name, label=old.label_id.name,
        )
        new.int_review_activity_id = user.partner_id.commercial_partner_id._int_review_alert(
            lead.company_id or self.env.company, body,
            self.env._("Review replaced document: %(label)s", label=old.label_id.name),
            lead=lead,
        )
        return new


class CrmLead(models.Model):
    _inherit = "crm.lead"

    # The dealer's documents on the lead's Documents tab, from the linked customer's company contact.
    int_dealer_certificate_ids = fields.Many2many(
        "int.dealer.certificate", string="Dealer Certificates", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
    )
    int_dealer_other_document_ids = fields.Many2many(
        "int.dealer.document", string="Other Dealer Documents", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
    )
    int_cert_status = fields.Selection(
        CERT_BADGE, string="Certificates", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
        help="The worst status among the dealer's current certificates.",
    )

    @api.depends("partner_id", "company_id")
    def _compute_int_dealer_files(self):
        Cert = self.env["int.dealer.certificate"]
        Document = self.env["int.dealer.document"]
        for lead in self:
            commercial = lead.partner_id.commercial_partner_id
            company = lead.company_id or self.env.company
            certificates = Cert.browse()
            # Requests made from this lead, plus everything on the dealer's account.
            domain = [("lead_id", "=", lead._origin.id)] if lead._origin.id else []
            if commercial._origin.id:
                certificates = Cert.search([
                    ("partner_id", "=", commercial._origin.id),
                    ("company_id", "=", company.id),
                    ("status", "not in", ("superseded", "rejected")),
                ])
                mine = ["&", ("partner_id", "=", commercial._origin.id), ("company_id", "=", company.id)]
                domain = ["|", *domain, *mine] if domain else mine
            documents = Document.search([*domain, ("status", "!=", "cancelled")], order="id desc") if domain else Document
            lead.int_dealer_certificate_ids = certificates
            lead.int_dealer_other_document_ids = documents
            lead.int_cert_status = int_cert_badge(certificates)

    def _int_application_number(self, cert_type):
        """The certificate number the dealer typed on this application, or ""."""
        self.ensure_one()
        name = APPLICATION_NUMBER_FIELDS.get(cert_type)
        if not name or name not in self._fields:
            return ""
        return (self.sudo()[name] or "").strip()[:64]

    def _int_documents_to_certificates(self, partner, company):
        """Put the application's business license and exemption certificate into the dealer's
        Certificates (My Portal → Documents) as Needs Details: the dealer adds the number and
        dates, then staff review it. The file is copied, so the lead keeps its own.

        Skipped when the dealer already has that type of certificate. Returns the certificates made.
        """
        self.ensure_one()
        Cert = self.env["int.dealer.certificate"].sudo()
        commercial = partner.commercial_partner_id
        existing = Cert._int_dealer_certificates(commercial, company)
        replaced = self.int_document_ids.int_replaces_id
        state = commercial.state_id or self.state_id
        made = Cert
        for code, cert_type in LABEL_CERT_TYPES.items():
            label = self.env["int.lead.document.label"]._int_by_code(code)
            document = self.sudo().int_document_ids.filtered(
                lambda doc: doc.label_id == label and doc not in replaced
            ).sorted("id")[-1:]
            if not label or not document:
                continue
            if existing.filtered(lambda cert: cert.cert_type == cert_type or cert.lead_document_id == document):
                continue
            source = document.attachment_id.with_context(bin_size=False)
            attachment = self.env["ir.attachment"].sudo().create({
                "name": source.name,
                "raw": source.raw,
                "res_model": Cert._name,
            })
            values = {
                "partner_id": commercial.id,
                "company_id": company.id,
                "cert_type": cert_type,
                "state_id": state.id,
                "cert_number": self._int_application_number(cert_type) or False,
                "attachment_id": attachment.id,
                "status": "needs_details",
                "lead_document_id": document.id,
            }
            if code == "tax_certificate":
                # Details staff entered on the Tax Exemption tab win over the application's.
                values.update(self._int_tax_certificate_details())
            cert = Cert.create(values)
            cert.message_post(
                body=self.env._("Made from %(file)s on the application %(lead)s. The dealer adds the details in My Portal.",
                                file=document.name, lead=self.name),
                subtype_xmlid="mail.mt_note",
            )
            made |= cert
        if made:
            self._int_document_log(self.env._(
                "Added to %(name)s's Certificates in My Portal: %(certs)s. The dealer fills in the details.",
                name=commercial.display_name,
                certs=", ".join(made.mapped("display_name")),
            ))
            # An exemption approved before the account existed approves its certificate now.
            self._int_sync_tax_certificate()
        return made


class ResPartner(models.Model):
    _inherit = "res.partner"

    int_certificate_count = fields.Integer(compute="_compute_int_certificate_count", groups="base.group_user")
    int_dealer_document_count = fields.Integer(compute="_compute_int_dealer_document_count", groups="base.group_user")
    # The dealer's documents on the contact form, person contacts included (from the company contact).
    int_dealer_certificate_ids = fields.Many2many(
        "int.dealer.certificate", string="Dealer Certificates", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
    )
    int_dealer_other_document_ids = fields.Many2many(
        "int.dealer.document", string="Other Dealer Documents", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
    )
    int_cert_status = fields.Selection(
        CERT_BADGE, string="Certificates", compute="_compute_int_dealer_files",
        groups="sales_team.group_sale_salesman,account.group_account_invoice",
        help="The worst status among the dealer's current certificates.",
    )

    def _compute_int_certificate_count(self):
        counts = dict(self.env["int.dealer.certificate"]._read_group(
            [("partner_id", "in", self.commercial_partner_id.ids), ("status", "not in", ("superseded", "rejected"))],
            ["partner_id"], ["__count"],
        ))
        for partner in self:
            partner.int_certificate_count = counts.get(partner.commercial_partner_id, 0)

    def _compute_int_dealer_document_count(self):
        counts = dict(self.env["int.dealer.document"]._read_group(
            [("partner_id", "in", self.commercial_partner_id.ids)], ["partner_id"], ["__count"],
        ))
        for partner in self:
            partner.int_dealer_document_count = counts.get(partner.commercial_partner_id, 0)

    def _compute_int_dealer_files(self):
        # The company record rules keep this to the companies the user has selected.
        for partner in self:
            commercial = partner.commercial_partner_id
            if not commercial.id:
                partner.int_dealer_certificate_ids = False
                partner.int_dealer_other_document_ids = False
                partner.int_cert_status = False
                continue
            partner.int_dealer_certificate_ids = self.env["int.dealer.certificate"].search([
                ("partner_id", "=", commercial.id), ("status", "not in", ("superseded", "rejected")),
            ])
            partner.int_dealer_other_document_ids = self.env["int.dealer.document"].search([
                ("partner_id", "=", commercial.id), ("status", "!=", "cancelled"),
            ], order="id desc")
            partner.int_cert_status = int_cert_badge(partner.int_dealer_certificate_ids)

    def _int_dealer_leads(self, company):
        """Every lead and opportunity of this dealer (its company contact and the people under it)."""
        commercial = self.commercial_partner_id
        if not commercial:
            return self.env["crm.lead"]
        return self.env["crm.lead"].sudo().with_context(active_test=False).search([
            ("partner_id", "child_of", commercial.id),
            ("company_id", "in", [company.id, False]),
        ])

    def _int_dealer_main_lead(self, company):
        """Where a dealer's upload alert goes: the newest open opportunity, else the newest open
        lead, else the newest won one. Lost (archived) ones are skipped."""
        leads = self._int_dealer_leads(company).filtered("active")
        return (
            leads.filtered(lambda lead: lead.type == "opportunity" and not lead.stage_id.is_won).sorted("id")[-1:]
            or leads.filtered(lambda lead: lead.type == "lead").sorted("id")[-1:]
            or leads.sorted("id")[-1:]
        )

    def _int_review_alert(self, company, body, summary, lead=None):
        """Note an upload that needs review, and give someone a to-do for it.

        The note goes on the lead (``lead``, else the dealer's main lead) and on the company
        contact. The to-do goes on the lead, or the contact when there is no lead, for the
        first of: the lead's salesperson, the contact's salesperson, the Certificate Reviewer
        in Settings, the sales team leader. Returns the to-do (empty when there is nobody).
        ``self`` is the dealer, or an empty partner for an applicant without a contact."""
        commercial = self.commercial_partner_id.sudo()
        lead = (lead or commercial._int_dealer_main_lead(company)).sudo()
        if lead:
            lead._int_document_log(body)
        if commercial:
            commercial.message_post(body=body, subtype_xmlid="mail.mt_note")
        reviewer = commercial._int_document_reviewer(company, lead)
        target = lead or commercial
        if not reviewer or not target:
            return self.env["mail.activity"]
        return target.activity_schedule(
            "mail.mail_activity_data_todo", user_id=reviewer.id, summary=summary, note=body,
        )

    def _int_application_documents(self, company):
        """The lead documents of this dealer's applications for ``company``, newest file of each
        replacement chain only. The Dealer Agreement label is left out; it has its own slot."""
        commercial = self.commercial_partner_id
        leads = self.env["crm.lead"].sudo().with_context(active_test=False).search([
            ("partner_id", "child_of", commercial.id),
            ("company_id", "in", [company.id, False]),
        ])
        documents = self.env["int.lead.document"].sudo().search([("lead_id", "in", leads.ids)])
        agreement = self.env["int.lead.document.label"]._int_by_code(AGREEMENT_LABEL)
        replaced = documents.int_replaces_id
        # Files that became certificates are shown there instead.
        moved = self.env["int.dealer.certificate"].sudo().search([
            ("lead_document_id", "in", documents.ids),
            ("status", "!=", "rejected"),
        ]).lead_document_id
        return documents.filtered(lambda doc: doc.label_id != agreement and doc not in replaced and doc not in moved)

    def _int_application_numbers(self, company):
        """{cert type: number} typed on this dealer's newest application that has one."""
        commercial = self.commercial_partner_id
        leads = self.env["crm.lead"].sudo().with_context(active_test=False).search([
            ("partner_id", "child_of", commercial.id),
            ("company_id", "in", [company.id, False]),
        ], order="id desc")
        numbers = {}
        for cert_type in APPLICATION_NUMBER_FIELDS:
            for lead in leads:
                number = lead._int_application_number(cert_type)
                if number:
                    numbers[cert_type] = number
                    break
        return numbers

    def _int_document_recipients(self):
        """Owner and Accountant logins with an email, else the company contact's email."""
        partner = self.commercial_partner_id
        users = partner._int_portal_family_users().filtered(
            lambda user: user.active and user.int_portal_role_value() in ("owner", "accountant")
        )
        return users.partner_id.filtered("email") or partner.filtered("email")

    def _int_document_reviewer(self, company, lead=None):
        """Who reviews a dealer's upload: the lead's salesperson, the dealer's salesperson, the
        Certificate Reviewer in Settings, then the sales team leader (the lead's team, else the
        dealer's). ``self`` may be empty for an applicant without a contact."""
        commercial = self.commercial_partner_id.sudo()
        lead = (lead or self.env["crm.lead"]).sudo()
        for user in (
            lead.user_id,
            commercial.user_id,
            company.sudo().int_cert_reviewer_id,
            lead.team_id.user_id,
            commercial.team_id.user_id,
        ):
            if int_active_internal(user):
                return user
        return self.env["res.users"]

    def _int_dealer_agreement(self, company):
        """The newest file under the Dealer Agreement label on this dealer's leads."""
        commercial = self.commercial_partner_id
        agreement = self.env["int.lead.document.label"]._int_by_code(AGREEMENT_LABEL)
        if not agreement:
            return self.env["int.lead.document"]
        leads = self.env["crm.lead"].sudo().with_context(active_test=False).search([
            ("partner_id", "child_of", commercial.id),
            ("company_id", "in", [company.id, False]),
        ])
        return self.env["int.lead.document"].sudo().search(
            [("lead_id", "in", leads.ids), ("label_id", "=", agreement.id)], order="id desc", limit=1,
        )

    def _int_portal_set_logo(self, user, filename, content):
        """The dealer's logo, on the company contact's image (``image_512`` and smaller are made from it)."""
        if not user.int_portal_can("manage_logo"):
            raise AccessError(self.env._("Only the account owner can change the logo."))
        int_check_upload(
            self.env, filename, content, ALLOWED_LOGOS, MAX_LOGO_BYTES,
            self.env._("Upload a PNG, JPG or WebP image."),
        )
        commercial = user.partner_id.commercial_partner_id.sudo()
        commercial.image_1920 = base64.b64encode(content)
        commercial.message_post(
            body=self.env._("%(user)s changed the logo from My Portal.", user=user.name),
            subtype_xmlid="mail.mt_note",
        )
        return commercial

    def action_int_view_dealer_documents(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("int_crm_customizations.int_dealer_document_action")
        commercial = self.commercial_partner_id
        action["domain"] = [("partner_id", "=", commercial.id)]
        action["context"] = {"default_partner_id": commercial.id}
        return action

    def action_int_view_certificates(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("int_crm_customizations.int_dealer_certificate_action")
        commercial = self.commercial_partner_id
        action["domain"] = [("partner_id", "=", commercial.id)]
        action["context"] = {"default_partner_id": commercial.id}
        return action


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _int_documents_page_ok(self, website):
        """Documents is for dealer portal logins: a dealer pricelist and a role that may view it."""
        user = self.env.user
        if user._is_public() or not user.share or not user.int_portal_can("view_documents"):
            return False
        return bool(self.env["product.template"]._int_is_dealer_contact(user.partner_id, website))
