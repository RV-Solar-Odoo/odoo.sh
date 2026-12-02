from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command

from .dealer_certificate import int_check_document

DOCUMENT_STATUSES = [
    ("requested", "Requested"),
    ("received", "New"),
    ("reviewed", "Reviewed"),
]


class IntDealerDocument(models.Model):
    """A file a dealer keeps on their account other than a certificate (a W-9, an insurance
    certificate), uploaded from My Portal → Documents, or one staff asked them for."""

    _name = "int.dealer.document"
    _description = "Dealer Document"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "partner_id, status, id desc"

    name = fields.Char(string="Document", required=True, tracking=True, help="What it is, e.g. W-9.")
    partner_id = fields.Many2one(
        "res.partner", string="Dealer", required=True, index=True, ondelete="cascade", tracking=True,
        help="The dealer's company contact.",
    )
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company,
    )
    status = fields.Selection(DOCUMENT_STATUSES, default="received", required=True, index=True, tracking=True)
    request_note = fields.Char(string="Note to Dealer", help="Shown with the request in My Portal and in the email.")
    requested_by_id = fields.Many2one("res.users", string="Requested By", readonly=True)
    requested_on = fields.Datetime(readonly=True)
    attachment_id = fields.Many2one("ir.attachment", string="File", ondelete="restrict")
    file_name = fields.Char(related="attachment_id.name")
    mimetype = fields.Char(related="attachment_id.mimetype")
    submitted_by_id = fields.Many2one("res.users", string="Uploaded By", readonly=True)
    submitted_on = fields.Datetime(string="Uploaded On", readonly=True)
    reviewed_by_id = fields.Many2one("res.users", string="Reviewed By", readonly=True)
    # Staff upload the file here from the form; create and write turn it into the attachment.
    upload = fields.Binary(store=False)
    upload_name = fields.Char(store=False)

    @api.model_create_multi
    def create(self, vals_list):
        uploads = []
        for vals in vals_list:
            uploads.append((vals.pop("upload", False), vals.pop("upload_name", False)))
            if vals.get("partner_id"):
                vals["partner_id"] = self.env["res.partner"].browse(vals["partner_id"]).commercial_partner_id.id
            if not vals.get("attachment_id") and not uploads[-1][0]:
                # No file: staff are asking the dealer for it.
                vals.setdefault("status", "requested")
                vals.setdefault("requested_by_id", self.env.user.id)
                vals.setdefault("requested_on", fields.Datetime.now())
        documents = super().create(vals_list)
        for document, (upload, upload_name) in zip(documents, uploads):
            if upload:
                document._int_attach_staff_upload(upload, upload_name)
        documents.filtered(lambda doc: doc.status == "requested")._int_send_request()
        return documents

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

    def _int_notify_upload(self, user):
        self.ensure_one()
        document = self.sudo()
        body = self.env._(
            "%(user)s uploaded %(file)s from My Portal.", user=user.name, file=document.file_name,
        )
        document.message_post(body=body, subtype_xmlid="mail.mt_note")
        document.partner_id.message_post(
            body=self.env._("%(user)s uploaded a document from My Portal: %(name)s (%(file)s).",
                            user=user.name, name=document.name, file=document.file_name),
            subtype_xmlid="mail.mt_note",
        )
        reviewer = document.partner_id._int_document_reviewer(document.company_id)
        todo = self.env.ref("mail.mail_activity_data_todo")
        document.activity_ids.filtered(lambda act: act.activity_type_id == todo).unlink()
        if reviewer:
            document.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=reviewer.id,
                summary=self.env._("New dealer document: %(name)s", name=document.name),
            )

    def _int_send_request(self):
        template = self.env.ref("int_crm_customizations.mail_dealer_document_request").sudo()
        for document in self:
            recipients = document.partner_id._int_document_recipients()
            if recipients:
                template.send_mail(document.id, email_values={"recipient_ids": [Command.set(recipients.ids)]})
            document.message_post(
                body=self.env._("Requested from the dealer by %(user)s.", user=self.env.user.name),
                subtype_xmlid="mail.mt_note",
            )

    # Staff

    def action_mark_reviewed(self):
        for document in self:
            if document.status != "received":
                raise UserError(self.env._("Only a new upload can be marked reviewed."))
            document.write({"status": "reviewed", "reviewed_by_id": self.env.user.id})
            todo = self.env.ref("mail.mail_activity_data_todo")
            document.sudo().activity_ids.filtered(lambda act: act.activity_type_id == todo).action_feedback(
                feedback=self.env._("Reviewed"),
            )
        return True

    def action_resend_request(self):
        self.filtered(lambda doc: doc.status == "requested")._int_send_request()
        return True

    def action_view_file(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self.attachment_id.id}",
            "target": "new",
        }
