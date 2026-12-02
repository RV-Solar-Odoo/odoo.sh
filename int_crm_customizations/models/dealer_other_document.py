import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tools import consteq, email_normalize

from .dealer_certificate import int_check_document

DOCUMENT_STATUSES = [
    ("requested", "Requested"),
    ("received", "New"),
    ("reviewed", "Reviewed"),
    ("cancelled", "Cancelled"),
]
CHANNELS = [
    ("portal", "My Portal"),
    ("link", "Upload Link"),
]
# How long a private upload link works. Send Request Again issues a new one.
LINK_DAYS = 30


class IntDealerDocument(models.Model):
    """A file a dealer keeps on their account other than a certificate (a W-9, an insurance
    certificate), uploaded from My Portal → Documents, or one staff asked them for.

    A request made from a lead goes one of two ways (``channel``): to My Portal when the lead's
    company is an approved dealer with a login, otherwise as a private upload link emailed to the
    lead. A file sent through the link lands on the lead's Documents tab.
    """

    _name = "int.dealer.document"
    _description = "Dealer Document"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "partner_id, status, id desc"

    name = fields.Char(string="Document", required=True, tracking=True, help="What it is, e.g. W-9.")
    partner_id = fields.Many2one(
        "res.partner", string="Dealer", index=True, ondelete="cascade", tracking=True,
        help="The dealer's company contact. Empty for a request sent as an upload link.",
    )
    lead_id = fields.Many2one(
        "crm.lead", string="Lead", index=True, ondelete="set null", tracking=True,
        help="The lead or opportunity the request was made from.",
    )
    channel = fields.Selection(CHANNELS, string="Sent To", default="portal", required=True, readonly=True)
    access_token = fields.Char(copy=False, groups="base.group_system")
    link_expires_on = fields.Datetime(string="Link Expires", readonly=True, copy=False)
    upload_url = fields.Char(compute="_compute_upload_url", compute_sudo=True)
    lead_document_id = fields.Many2one(
        "int.lead.document", string="Lead Document", readonly=True, ondelete="set null",
        help="Where a file sent through the upload link was filed.",
    )
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company,
    )
    status = fields.Selection(DOCUMENT_STATUSES, default="received", required=True, index=True, tracking=True)
    request_note = fields.Char(string="Note to Dealer", help="Shown with the request in My Portal and in the email.")
    requested_by_id = fields.Many2one("res.users", string="Requested By", readonly=True)
    requested_on = fields.Datetime(readonly=True)
    attachment_id = fields.Many2one("ir.attachment", string="File", ondelete="set null")
    file_name = fields.Char(related="attachment_id.name")
    mimetype = fields.Char(related="attachment_id.mimetype")
    submitted_by_id = fields.Many2one("res.users", string="Uploaded By", readonly=True)
    submitted_on = fields.Datetime(string="Uploaded On", readonly=True)
    reviewed_by_id = fields.Many2one("res.users", string="Reviewed By", readonly=True)
    # Staff upload the file here from the form; create and write turn it into the attachment.
    upload = fields.Binary(store=False)
    upload_name = fields.Char(store=False)

    @api.depends("channel", "access_token")
    def _compute_upload_url(self):
        for document in self:
            base = document.get_base_url()
            if document.channel == "link" and document.id and document.access_token:
                document.upload_url = f"{base}/dealer-documents/upload/{document.id}/{document.access_token}"
            else:
                document.upload_url = f"{base}/my/documents#int_documents_other"

    @api.constrains("partner_id", "lead_id")
    def _check_partner_or_lead(self):
        for document in self:
            if not document.partner_id and not document.lead_id:
                raise ValidationError(self.env._("Choose the dealer, or request the document from a lead."))

    @api.model_create_multi
    def create(self, vals_list):
        uploads = []
        for vals in vals_list:
            uploads.append((vals.pop("upload", False), vals.pop("upload_name", False)))
            if vals.get("partner_id"):
                vals["partner_id"] = self.env["res.partner"].browse(vals["partner_id"]).commercial_partner_id.id
            if not vals.get("attachment_id") and not uploads[-1][0]:
                # No file: staff are asking for it.
                vals.setdefault("status", "requested")
                vals.setdefault("requested_by_id", self.env.user.id)
                vals.setdefault("requested_on", fields.Datetime.now())
                if vals.get("lead_id") and not vals.get("partner_id"):
                    self._int_route_request(vals)
            elif vals.get("lead_id") and not vals.get("company_id"):
                vals["company_id"] = (self.env["crm.lead"].browse(vals["lead_id"]).company_id or self.env.company).id
        documents = super().create(vals_list)
        for document, (upload, upload_name) in zip(documents, uploads):
            if upload:
                document._int_attach_staff_upload(upload, upload_name)
        requested = documents.filtered(lambda doc: doc.status == "requested")
        for document in requested.filtered(lambda doc: doc.channel == "link"):
            document.sudo().access_token = secrets.token_urlsafe(24)
        requested._int_send_request()
        return documents

    @api.model
    def _int_route_request(self, vals):
        """Fill ``vals`` for a request made from a lead: My Portal for an approved dealer with a
        login, otherwise a private upload link emailed to the lead."""
        lead = self.env["crm.lead"].browse(vals["lead_id"]).sudo()
        company = lead.company_id or self.env.company
        vals["company_id"] = company.id
        dealer = lead.partner_id.commercial_partner_id
        if dealer and self._int_is_portal_dealer(dealer, company):
            vals.update({"partner_id": dealer.id, "channel": "portal"})
            return
        if not lead._int_request_email():
            raise UserError(self.env._("Add an email to %(lead)s before requesting a document.", lead=lead.name))
        # The token itself is set after create: only administrators may write it.
        vals.update({
            "channel": "link",
            "link_expires_on": fields.Datetime.now() + timedelta(days=LINK_DAYS),
        })

    @api.model
    def _int_is_portal_dealer(self, partner, company):
        """An approved dealer (the shop's dealer pricing rule) with an active portal login,
        so they can upload in My Portal → Documents."""
        if not partner._int_portal_family_users().filtered("active"):
            return False
        website = self.env["website"].sudo().search([("company_id", "=", company.id)], limit=1)
        Template = self.env["product.template"].sudo().with_context(int_pricing_partner_id=partner.id)
        return bool(Template._int_is_dealer_contact(partner, website))

    def write(self, vals):
        upload = vals.pop("upload", False)
        upload_name = vals.pop("upload_name", False)
        res = super().write(vals)
        if upload:
            for document in self:
                document._int_attach_staff_upload(upload, upload_name)
        return res

    def _int_attach_staff_upload(self, upload, upload_name):
        self.ensure_one()
        attachment = self.env["ir.attachment"].sudo().create({
            "name": upload_name or self.name,
            "datas": upload,
            "res_model": self._name,
            "res_id": self.id,
        })
        self.write({
            "attachment_id": attachment.id,
            "status": "reviewed",
            "submitted_by_id": self.env.user.id,
            "submitted_on": fields.Datetime.now(),
            "reviewed_by_id": self.env.user.id,
        })

    # Portal

    @api.model
    def _int_dealer_documents(self, partner, company):
        """What My Portal → Documents lists under Other Documents: requests first, then files."""
        commercial = partner.commercial_partner_id
        documents = self.sudo().search([
            ("partner_id", "=", commercial.id),
            ("company_id", "=", company.id),
            ("status", "!=", "cancelled"),
        ], order="id desc")
        return documents.sorted(lambda doc: doc.status != "requested")

    @api.model
    def _int_portal_upload(self, user, company, description, filename, content, request_id=None):
        """A dealer uploads a document from My Portal, either into a staff request
        (``request_id``) or as a new one described by ``description``."""
        if not user.int_portal_can("manage_certificates"):
            raise AccessError(self.env._("You can't add documents for this account."))
        commercial = user.partner_id.commercial_partner_id
        int_check_document(self.env, filename, content)
        if request_id:
            document = self._int_dealer_documents(commercial, company).filtered(lambda doc: doc.id == request_id)
            if not document:
                raise AccessError(self.env._("That request isn't on your account."))
            if document.status != "requested":
                raise UserError(self.env._("That document was already uploaded."))
        else:
            description = " ".join((description or "").split())[:120]
            if not description:
                raise UserError(self.env._("Say what the document is."))
            document = self.sudo().create({
                "name": description,
                "partner_id": commercial.id,
                "company_id": company.id,
                "status": "received",
                "attachment_id": False,
                # create() treats no file as a request; the file is attached just below.
                "requested_by_id": False,
                "requested_on": False,
            })
        attachment = self.env["ir.attachment"].sudo().create({
            "name": filename,
            "raw": content,
            "res_model": self._name,
            "res_id": document.id,
        })
        document.write({
            "attachment_id": attachment.id,
            "status": "received",
            "submitted_by_id": user.id,
            "submitted_on": fields.Datetime.now(),
        })
        document._int_notify_upload(user)
        return document

    def _int_notify_upload(self, user=None):
        """Note the upload on the request, the dealer's contact and the lead, and give the
        salesperson a to-do. ``user`` is the portal login, or None for the upload link."""
        self.ensure_one()
        document = self.sudo()
        who = user.name if user else (document.lead_id.contact_name or document.lead_id.partner_name
                                      or document.lead_id.email_from or self.env._("The applicant"))
        where = self.env._("My Portal") if user else self.env._("the upload link")
        body = self.env._(
            "%(who)s uploaded %(name)s (%(file)s) from %(where)s.",
            who=who, name=document.name, file=document.file_name, where=where,
        )
        document.message_post(body=body, subtype_xmlid="mail.mt_note")
        if document.partner_id:
            document.partner_id.message_post(body=body, subtype_xmlid="mail.mt_note")
        if document.lead_id:
            document.lead_id._int_document_log(body)
        reviewer = document._int_reviewer()
        todo = self.env.ref("mail.mail_activity_data_todo")
        document.activity_ids.filtered(lambda act: act.activity_type_id == todo).unlink()
        if reviewer:
            document.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=reviewer.id,
                summary=self.env._("New dealer document: %(name)s", name=document.name),
            )

    def _int_reviewer(self):
        """The lead's salesperson, else the dealer's, else the certificate reviewer in Settings."""
        self.ensure_one()
        salesperson = self.lead_id.user_id
        if salesperson and salesperson.active and not salesperson.share:
            return salesperson
        if self.partner_id:
            return self.partner_id._int_document_reviewer(self.company_id)
        return self.company_id.int_cert_reviewer_id

    def _int_send_request(self):
        template = self.env.ref("int_crm_customizations.mail_dealer_document_request").sudo()
        for document in self:
            if document.channel == "link":
                email = document.lead_id.sudo()._int_request_email()
                if email:
                    template.send_mail(document.id, email_values={"email_to": email, "recipient_ids": []})
                sent_to = email
            else:
                recipients = document.partner_id._int_document_recipients()
                if recipients:
                    template.send_mail(document.id, email_values={"recipient_ids": [Command.set(recipients.ids)]})
                sent_to = ", ".join(recipients.mapped("email"))
            body = self.env._(
                "%(user)s requested %(name)s (%(how)s, sent to %(to)s).",
                user=self.env.user.name,
                name=document.name,
                how=self.env._("upload link, works for %(days)s days", days=LINK_DAYS) if document.channel == "link"
                else self.env._("in My Portal → Documents"),
                to=sent_to or self.env._("nobody: no email"),
            )
            document.message_post(body=body, subtype_xmlid="mail.mt_note")
            if document.lead_id:
                document.lead_id._int_document_log(body)

    # Upload link (no sign-in)

    @api.model
    def _int_link_request(self, document_id, token):
        """The request this link is for, or an empty recordset when the id and token don't match."""
        document = self.sudo().browse(document_id).exists()
        if not document or document.channel != "link" or not token or not document.access_token:
            return self.browse()
        return document if consteq(document.access_token, token) else self.browse()

    def _int_link_state(self):
        """open, expired, done or cancelled."""
        self.ensure_one()
        if self.status == "cancelled":
            return "cancelled"
        if self.status != "requested":
            return "done"
        if not self.link_expires_on or self.link_expires_on < fields.Datetime.now():
            return "expired"
        return "open"

    def _int_link_upload(self, filename, content):
        """File an upload sent through the link on the lead's Documents tab, under a label
        named after the request (a matching starting label such as Business License is reused)."""
        self.ensure_one()
        document = self.sudo()
        if document._int_link_state() != "open":
            raise UserError(self.env._("This upload link no longer works. Ask us for a new one."))
        int_check_document(self.env, filename, content)
        lead = document.lead_id
        if not lead:
            raise UserError(self.env._("This upload link no longer works. Ask us for a new one."))
        attachment = self.env["ir.attachment"].sudo().create({
            "name": filename,
            "raw": content,
            "res_model": "crm.lead",
            "res_id": lead.id,
        })
        label = self.env["int.lead.document.label"].sudo()._int_for_form_field(document.name)
        lead_document = self.env["int.lead.document"].sudo().with_context(int_document_no_log=True).create({
            "lead_id": lead.id,
            "label_id": label.id,
            "attachment_id": attachment.id,
        })
        document.write({
            "attachment_id": attachment.id,
            "lead_document_id": lead_document.id,
            "status": "received",
            "submitted_on": fields.Datetime.now(),
            "access_token": False,
        })
        document._int_notify_upload()
        return document

    # Staff

    def action_mark_reviewed(self):
        for document in self:
            if document.status != "received":
                raise UserError(self.env._("Only a new upload can be marked reviewed."))
            document.write({"status": "reviewed", "reviewed_by_id": self.env.user.id})
            if document.lead_document_id and not document.lead_document_id.reviewed:
                document.lead_document_id.sudo().write({
                    "reviewed": True,
                    "reviewed_by_id": self.env.user.id,
                    "reviewed_on": fields.Datetime.now(),
                })
            todo = self.env.ref("mail.mail_activity_data_todo")
            document.sudo().activity_ids.filtered(lambda act: act.activity_type_id == todo).action_feedback(
                feedback=self.env._("Reviewed"),
            )
        return True

    def action_resend_request(self):
        """Email the request again. An upload link gets a new link, good for another 30 days."""
        for document in self.filtered(lambda doc: doc.status == "requested"):
            if document.channel == "link":
                document.sudo().write({
                    "access_token": secrets.token_urlsafe(24),
                    "link_expires_on": fields.Datetime.now() + timedelta(days=LINK_DAYS),
                })
            document._int_send_request()
        return True

    def action_cancel_request(self):
        for document in self.filtered(lambda doc: doc.status == "requested"):
            document.sudo().write({"status": "cancelled", "access_token": False})
            body = self.env._("%(user)s cancelled the request for %(name)s.", user=self.env.user.name, name=document.name)
            document.message_post(body=body, subtype_xmlid="mail.mt_note")
            if document.lead_id:
                document.lead_id._int_document_log(body)
        return True

    def action_view_file(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self.attachment_id.id}",
            "target": "new",
        }


class CrmLead(models.Model):
    _inherit = "crm.lead"

    int_document_request_ids = fields.One2many("int.dealer.document", "lead_id", string="Document Requests")

    def _int_request_email(self):
        self.ensure_one()
        return email_normalize(self.email_from or self.partner_id.email or "") or ""

    def action_int_request_document(self):
        """Ask the applicant or dealer for a document. Where it goes is decided on save."""
        self.ensure_one()
        if not self._int_request_email():
            raise UserError(self.env._("Add an email to this lead before requesting a document."))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Request Document"),
            "res_model": "int.dealer.document",
            "view_mode": "form",
            "views": [(self.env.ref("int_crm_customizations.int_dealer_document_view_form_request").id, "form")],
            "target": "new",
            "context": {
                "default_lead_id": self.id,
                "default_company_id": (self.company_id or self.env.company).id,
            },
        }
