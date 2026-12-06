from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_normalize, format_date

from .lead_application import US_STATE_DOMAIN
from .res_partner import TAX_EXEMPTION_REASONS

EXEMPT_FISCAL_POSITION = "Wholesale — tax exempt"
# Lead field -> dealer certificate field, for the details entered on the Tax Exemption tab.
TAX_CERT_DETAIL_FIELDS = {
    "int_tax_cert_state_id": "state_id",
    "int_tax_cert_number": "cert_number",
    "int_tax_cert_issue_date": "issue_date",
    "int_tax_cert_expiration_date": "expiration_date",
}
GRANT_GROUPS = ("sales_team.group_sale_manager", "account.group_account_invoice")


class CrmLead(models.Model):
    _inherit = "crm.lead"

    x_is_tax_exempt = fields.Boolean(string="Tax Exempt?", default=False)
    x_tax_exemption_reason = fields.Selection(
        TAX_EXEMPTION_REASONS,
        string="Tax Exemption Reason",
        compute="_compute_x_tax_exemption_reason",
        store=True,
        readonly=False,
    )
    x_tax_exemption_document = fields.Binary(string="Tax Exemption Certificate", attachment=True)
    x_tax_exemption_document_filename = fields.Char()
    int_document_ids = fields.One2many("int.lead.document", "lead_id", string="Documents")
    int_tax_certificate_id = fields.Many2one(
        "int.lead.document",
        string="Tax Exemption Certificate Document",
        compute="_compute_int_tax_certificate",
    )
    int_tax_certificate_status = fields.Selection(
        [
            ("missing", "Missing"),
            ("pending", "Not reviewed yet"),
            ("reviewed", "Reviewed ✓"),
        ],
        string="Certificate",
        compute="_compute_int_tax_certificate",
    )
    # The certificate itself, shown on the Tax Exemption tab: a PDF, an image, or a file to download.
    int_tax_certificate_file = fields.Binary(string="Certificate File", compute="_compute_int_tax_certificate_file", attachment=False)
    int_tax_certificate_filename = fields.Char(compute="_compute_int_tax_certificate_file")
    int_tax_certificate_pdf = fields.Binary(string="Certificate PDF", compute="_compute_int_tax_certificate_file", attachment=False)
    int_tax_certificate_image = fields.Binary(string="Certificate Image", compute="_compute_int_tax_certificate_file", attachment=False)
    # Optional, entered by staff on the Tax Exemption tab. They fill in the dealer's
    # Sales Tax Exemption certificate in My Portal, so the dealer needn't.
    int_tax_cert_state_id = fields.Many2one("res.country.state", string="Issuing State", domain=US_STATE_DOMAIN)
    int_tax_cert_number = fields.Char(string="Certificate Number")
    int_tax_cert_issue_date = fields.Date(string="Issued")
    int_tax_cert_expiration_date = fields.Date(string="Expires", help="Leave empty when the certificate doesn't expire.")
    int_is_dealer_application = fields.Boolean(
        string="Dealer Application",
        readonly=True,
        copy=False,
        help="Sent from the dealer application on the website. Create Dealer Account converts it.",
    )
    int_dealer_account_on = fields.Datetime(string="Dealer Account Created", readonly=True, copy=False)
    x_tax_exemption_approved = fields.Boolean(
        string="Exemption Approved",
        compute="_compute_x_tax_exemption_approved",
        store=True,
        readonly=True,
        copy=False,
    )

    @api.depends("x_is_tax_exempt")
    def _compute_x_tax_exemption_reason(self):
        for lead in self:
            if not lead.x_is_tax_exempt:
                lead.x_tax_exemption_reason = False

    @api.depends("int_document_ids.label_id", "int_document_ids.reviewed")
    def _compute_int_tax_certificate(self):
        label = self.env["int.lead.document.label"]._int_by_code("tax_certificate")
        for lead in self:
            certificates = lead.int_document_ids.filtered(lambda doc: doc.label_id == label)
            # A reviewed certificate wins over a newer unreviewed upload.
            certificate = certificates.filtered("reviewed")[-1:] or certificates[-1:]
            lead.int_tax_certificate_id = certificate
            if not certificate:
                lead.int_tax_certificate_status = "missing"
            else:
                lead.int_tax_certificate_status = "reviewed" if certificate.reviewed else "pending"

    @api.depends("int_tax_certificate_id")
    def _compute_int_tax_certificate_file(self):
        for lead in self:
            attachment = lead.int_tax_certificate_id.sudo().attachment_id.with_context(bin_size=False)
            data = attachment.datas if attachment else False
            mimetype = attachment.mimetype or ""
            lead.int_tax_certificate_file = data
            lead.int_tax_certificate_filename = attachment.name or False
            lead.int_tax_certificate_pdf = data if mimetype == "application/pdf" else False
            lead.int_tax_certificate_image = data if mimetype.startswith("image/") else False

    def _int_document_log(self, body):
        self.ensure_one()
        self.sudo().message_post(body=body, subtype_xmlid="mail.mt_note")

    def _int_certificate_to_document(self):
        """Move an uploaded Tax Exemption Certificate onto the Documents tab.

        The website form and older leads put it in x_tax_exemption_document, which
        the chatter's Files area does not show. It becomes a plain attachment instead.
        """
        label = self.env["int.lead.document.label"]._int_by_code("tax_certificate")
        Document = self.env["int.lead.document"].sudo().with_context(int_document_no_log=True)
        for lead in self.sudo().with_context(bin_size=False):
            data = lead.x_tax_exemption_document
            if not data or not label:
                continue
            Document.create({
                "lead_id": lead.id,
                "label_id": label.id,
                "upload": data,
                "upload_name": lead.x_tax_exemption_document_filename or label.name,
            })
            lead.write({"x_tax_exemption_document": False, "x_tax_exemption_document_filename": False})

    def _int_copy_documents_to_partner(self, partner, documents=None):
        """Copy reviewed documents to partner and note what was copied and what was skipped."""
        self.ensure_one()
        documents = self.int_document_ids if documents is None else documents
        copied = documents._int_copy_to_partner(partner)
        skipped = documents.filtered(lambda doc: not doc.reviewed)
        if not copied and not skipped:
            return copied
        lines = []
        if copied:
            lines.append(self.env._(
                "Copied to %(partner)s: %(files)s.",
                partner=partner.display_name,
                files=", ".join(f"{doc.label_id.name} ({doc.name})" for doc in copied),
            ))
        if skipped:
            lines.append(self.env._(
                "Not copied because they are not reviewed: %(files)s.",
                files=", ".join(f"{doc.label_id.name} ({doc.name})" for doc in skipped),
            ))
        body = " ".join(lines)
        self._int_document_log(body)
        if copied:
            partner.sudo().message_post(
                body=self.env._("Documents from %(lead)s: %(body)s", lead=self.name, body=body),
                subtype_xmlid="mail.mt_note",
            )
        return copied

    @api.depends("x_is_tax_exempt")
    def _compute_x_tax_exemption_approved(self):
        # A readonly compute can't fall back on the stored value in the form, so read it from _origin.
        for lead in self:
            lead.x_tax_exemption_approved = lead.x_is_tax_exempt and lead._origin.x_tax_exemption_approved

    def _int_check_can_approve(self, vals):
        # Readonly only binds the form, and approval removes tax, so check the write too.
        if not vals.get("x_tax_exemption_approved") or self.env.su:
            return
        if not any(self.env.user.has_group(group) for group in GRANT_GROUPS):
            raise AccessError(self.env._("Only sales administrators and invoicing users can grant a tax exemption."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._int_check_can_approve(vals)
        leads = super().create(vals_list)
        leads.filtered("x_tax_exemption_document")._int_certificate_to_document()
        for lead in leads.filtered("x_tax_exemption_approved"):
            lead._int_apply_tax_exemption()
        return leads

    def write(self, vals):
        self._int_check_can_approve(vals)
        if vals.get("x_tax_exemption_document"):
            res = self._int_write_approval(vals)
            self._int_certificate_to_document()
        else:
            res = self._int_write_approval(vals)
        if any(name in vals for name in TAX_CERT_DETAIL_FIELDS):
            self._int_sync_tax_certificate()
        return res

    def _int_write_approval(self, vals):
        if "partner_id" not in vals and "x_tax_exemption_approved" not in vals:
            return super().write(vals)
        # Conversion and linking a contact both arrive here. Comparing with the old values
        # means a repeat write can't overwrite what accounting has since changed on the contact.
        before = {lead.id: (lead.x_tax_exemption_approved, lead.partner_id.id) for lead in self}
        res = super().write(vals)
        for lead in self.filtered("x_tax_exemption_approved"):
            if before[lead.id] != (True, lead.partner_id.id):
                lead._int_apply_tax_exemption()
        return res

    def _int_tax_exemption_reason_label(self):
        self.ensure_one()
        field = self._fields["x_tax_exemption_reason"]
        return dict(field._description_selection(self.env)).get(self.x_tax_exemption_reason)

    def action_int_open_dealer_invite(self):
        """Ask for the pricelist, then set it, tag the contact, and email the login."""
        self.ensure_one()
        if not email_normalize(self.email_from or self.partner_id.email or ""):
            raise UserError(self.env._("Add an email, or link a contact, before creating the dealer account."))
        company = self.company_id or self.env.company
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Create Dealer Account"),
            "res_model": "int.dealer.invite",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_lead_id": self.id,
                "default_company_id": company.id,
            },
        }

    def action_int_send_dealer_account_email(self):
        """Send the account email for this application.

        If the email already has a portal login, the application is linked to that
        contact so a checkout account and a later dealer application stay one login.
        """
        self.ensure_one()
        partner = self._int_account_partner()
        if self._int_link_account_partner(partner):
            self.message_post(
                body=self.env._(
                    "Linked this application to %(name)s because %(email)s already has a portal login.",
                    name=partner.display_name,
                    email=partner.email,
                ),
                subtype_xmlid="mail.mt_note",
            )
        return partner.action_int_send_dealer_account_email()

    def _int_account_partner(self):
        self.ensure_one()
        email = email_normalize(self.email_from or self.partner_id.email or "")
        if not email:
            raise UserError(self.env._("Add an email, or link a contact, before sending the account email."))
        partners = self.env["res.partner"].search([("email_normalized", "=", email)])
        if self.partner_id:
            family = self.partner_id.commercial_partner_id | self.partner_id.commercial_partner_id.child_ids
            owned = (partners & family).filtered(
                lambda partner: partner.with_context(active_test=False).user_ids
            )
            if owned:
                return owned[:1]
        with_login = partners.filtered(lambda partner: partner.with_context(active_test=False).user_ids)
        if with_login:
            return with_login[:1]
        if self.partner_id:
            return self.partner_id
        if partners:
            return partners[:1]
        # A new dealer: create the company and the person with the application's
        # addresses, as converting the lead does.
        self._handle_partner_assignment(create_missing=True)
        if self.company_id:
            commercial = self.partner_id.commercial_partner_id
            (self.partner_id | commercial | commercial.child_ids).filtered(
                lambda partner: not partner.company_id
            ).write({"company_id": self.company_id.id})
        return self.partner_id

    def action_grant_tax_exemption(self):
        """Approve Exemption on the Tax Exemption tab: mark the certificate reviewed, grant the
        exemption (copied to the contact once there is one) and approve the dealer's Sales Tax
        Exemption certificate in My Portal, with any details entered on the tab."""
        self._int_check_can_approve({"x_tax_exemption_approved": True})
        for lead in self:
            if not lead.x_is_tax_exempt:
                raise UserError(self.env._("Tick Tax Exempt? before approving the exemption."))
            if not lead.x_tax_exemption_reason:
                raise UserError(self.env._("Choose a Tax Exemption Reason before approving the exemption."))
            # The certificate isn't required: whoever approves decides. The note says
            # when it was approved without one.
            certificate = lead.int_tax_certificate_id
            if certificate and not certificate.reviewed:
                certificate.sudo().write({"reviewed": True})
            lead.write({"x_tax_exemption_approved": True})
            body = self.env._(
                "Tax exemption approved by %(user)s on %(date)s (%(reason)s)",
                user=self.env.user.name,
                date=format_date(self.env, fields.Date.context_today(lead)),
                reason=lead._int_tax_exemption_reason_label(),
            )
            if not certificate:
                body += " " + self.env._("with no certificate on file.")
            lead.message_post(body=body, subtype_xmlid="mail.mt_note")
            lead._int_sync_tax_certificate()
        return True

    def action_int_revoke_tax_exemption(self):
        """Undo an approval: the contact loses the exemption and the tax-exempt fiscal position."""
        self._int_check_can_approve({"x_tax_exemption_approved": True})
        for lead in self.filtered("x_tax_exemption_approved"):
            lead.write({"x_tax_exemption_approved": False})
            lead._int_unapply_tax_exemption()
            lead.message_post(
                body=self.env._("Tax exemption revoked by %(user)s.", user=self.env.user.name),
                subtype_xmlid="mail.mt_note",
            )
        return True

    def _int_unapply_tax_exemption(self):
        self.ensure_one()
        target = self.sudo().partner_id.commercial_partner_id
        if not target:
            return
        company = self.company_id or self.env.company
        target = target.with_company(company)
        values = {"x_is_tax_exempt": False}
        if target.property_account_position_id.name == EXEMPT_FISCAL_POSITION:
            values["property_account_position_id"] = False
        target.write(values)
        target.message_post(
            body=self.env._("Tax exemption revoked on %(lead)s.", lead=self.name),
            subtype_xmlid="mail.mt_note",
        )

    def _int_tax_certificates(self):
        """The dealer certificates made from this lead's tax exemption certificate."""
        self.ensure_one()
        label = self.env["int.lead.document.label"]._int_by_code("tax_certificate")
        documents = self.sudo().int_document_ids.filtered(lambda doc: doc.label_id == label)
        if not documents:
            return self.env["int.dealer.certificate"].sudo()
        return self.env["int.dealer.certificate"].sudo().search([
            ("lead_document_id", "in", documents.ids),
            ("status", "not in", ("superseded", "rejected")),
        ])

    def _int_tax_certificate_details(self):
        """{certificate field: value} for the details entered on the Tax Exemption tab."""
        self.ensure_one()
        details = {}
        for lead_field, cert_field in TAX_CERT_DETAIL_FIELDS.items():
            value = self[lead_field]
            if value:
                details[cert_field] = value.id if lead_field == "int_tax_cert_state_id" else value
        return details

    def _int_sync_tax_certificate(self):
        """Copy the Tax Exemption tab's details onto the dealer's Sales Tax Exemption certificate,
        and approve it when the exemption is approved, so the dealer has nothing left to fill in."""
        from .dealer_certificate import WAITING  # dealer_certificate imports this module
        for lead in self:
            for cert in lead._int_tax_certificates():
                details = lead._int_tax_certificate_details()
                if details:
                    cert.write(details)
                if lead.x_tax_exemption_approved and cert.status in WAITING:
                    cert.action_approve()
                    cert.message_post(
                        body=self.env._("Approved with the tax exemption on %(lead)s.", lead=lead.name),
                        subtype_xmlid="mail.mt_note",
                    )

    def _int_dealer_account_created(self, partner):
        """After Create Dealer Account: remember it, and turn the lead into an opportunity in
        the first stage. Returns the stage when it was converted."""
        self.ensure_one()
        self.write({"int_dealer_account_on": fields.Datetime.now()})
        if self.type != "lead" or not self.active:
            return self.env["crm.stage"]
        self.convert_opportunity(self.partner_id or partner)
        stage = self._stage_find(team_id=self.team_id.id, domain=[("fold", "=", False)])
        if stage:
            self.stage_id = stage
        self.message_post(
            body=self.env._("Converted to an opportunity in %(stage)s.", stage=self.stage_id.name),
            subtype_xmlid="mail.mt_note",
        )
        return self.stage_id

    def _int_apply_tax_exemption(self):
        """Copy an approved exemption to the customer's company, which syncs its child contacts."""
        self.ensure_one()
        target = self.sudo().partner_id.commercial_partner_id
        if not target:
            return
        company = self.company_id or self.env.company
        positions = self.env["account.fiscal.position"].sudo()
        position = positions.search([
            ("name", "=", EXEMPT_FISCAL_POSITION),
            *positions._check_company_domain(company),
        ], limit=1)
        if not position:
            raise UserError(self.env._(
                'The fiscal position "%(name)s" does not exist. Create it in Accounting, then try again.',
                name=EXEMPT_FISCAL_POSITION,
            ))
        # A form call can carry bin_size, which would copy the file's size in place of the file.
        lead = self.sudo().with_context(bin_size=False)
        certificate = lead.int_tax_certificate_id
        values = {
            "x_is_tax_exempt": True,
            "x_tax_exemption_reason": lead.x_tax_exemption_reason,
            "property_account_position_id": position.id,
        }
        # Granted without a certificate: keep any certificate the contact already has.
        if certificate:
            values["x_tax_exemption_document"] = certificate._int_datas()
            values["x_tax_exemption_document_filename"] = certificate.name
        target.with_company(company).write(values)
        target.message_post(
            body=self.env._(
                "Tax exemption applied from %(lead)s (%(reason)s). Fiscal position set to %(position)s.",
                lead=self.name,
                reason=self._int_tax_exemption_reason_label(),
                position=position.name,
            ),
            subtype_xmlid="mail.mt_note",
        )
