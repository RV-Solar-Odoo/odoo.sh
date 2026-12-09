import json
from urllib.parse import urlencode

from odoo import http
from odoo.http import request
from odoo.tools.mimetypes import guess_mimetype

from odoo.addons.website.controllers.form import WebsiteForm

EXEMPT_FIELD = "x_is_tax_exempt"
# The pre-module Studio checkbox. The live form has used it in place of EXEMPT_FIELD.
STUDIO_EXEMPT_FIELD = "x_studio_tax_exempt"
REASON_FIELD = "x_tax_exemption_reason"
DOCUMENT_FIELD = "x_tax_exemption_document"
# Extension -> content types it may be detected as. Older libmagic calls BMP image/x-ms-bmp.
ALLOWED_DOCUMENTS = {
    ".pdf": {"application/pdf"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".bmp": {"image/bmp", "image/x-ms-bmp"},
}


# Only the dealer application has this field (the State dropdown); the contact form makes leads too.
APPLICATION_MARKER = "int_state_id"
APPLICATION_SESSION_KEY = "int_dealer_application_lead_id"
THANKS_PAGE = "/dealer-application/thank-you"


def int_form_record_id(response):
    """The record id in the website form's JSON answer, or None."""
    body = getattr(response, "data", response)
    if isinstance(body, bytes):
        body = body.decode()
    try:
        data = json.loads(body)
    except (TypeError, ValueError):
        return None
    record_id = data.get("id") if isinstance(data, dict) else None
    return record_id if isinstance(record_id, int) else None


# Labels the website editor gives the upload when it is added as a custom field
# instead of the lead's Tax Exemption Certificate field. Compared lowercased.
DOCUMENT_LABELS = {"exemption certificate", "tax exemption certificate"}


def _int_base_name(key):
    return key.split("[", 1)[0]


def int_bind_tax_exemption_document(params):
    """Send a custom "Exemption Certificate" upload to the lead's certificate field.

    The live form's upload was built in the editor as a custom field, so it posts
    as "Exemption Certificate[0][0]" and would only be attached to the chatter.
    Renamed, Odoo stores it on x_tax_exemption_document like the bound field.
    """
    for key in list(params):
        if _int_base_name(key).strip().lower() in DOCUMENT_LABELS:
            value = params.pop(key)
            params[DOCUMENT_FIELD + key[len(_int_base_name(key)):]] = value


def int_tax_exemption_error(env, params):
    """Check the claim, and drop what a dealer filled in before unticking the box.

    The certificate is optional here: an applicant can send the claim without it.
    Grant Tax Exemption still needs it (the Tax Exemption tab shows it as Missing).
    """
    int_bind_tax_exemption_document(params)
    # Either checkbox counts, and the lead gets the module's tick so the
    # Tax Exemption tab and Grant Tax Exemption see the claim.
    if params.get(STUDIO_EXEMPT_FIELD) and not params.get(EXEMPT_FIELD):
        params[EXEMPT_FIELD] = params[STUDIO_EXEMPT_FIELD]
    # The website form sends a file under an indexed name, like field[0][0].
    document_keys = [key for key in params if _int_base_name(key) == DOCUMENT_FIELD]
    if not params.get(EXEMPT_FIELD):
        params.pop(REASON_FIELD, None)
        for key in document_keys:
            params.pop(key)
        return None

    reasons = env["crm.lead"]._fields[REASON_FIELD].get_values(env)
    if params.get(REASON_FIELD) not in reasons:
        return env._("Please choose a tax exemption reason.")

    documents = [params[key] for key in document_keys if getattr(params[key], "filename", "")]
    for document in documents:
        extension = "." + document.filename.rsplit(".", 1)[-1].lower()
        content = document.stream.read(1024)
        document.stream.seek(0)
        if guess_mimetype(content) not in ALLOWED_DOCUMENTS.get(extension, ()):
            return env._("Your tax exemption certificate must be a PDF, JPG, PNG or BMP file.")
    return None


# Posted with the application but not answers. A bare number is a record id, not something to quote.
APPLICATION_EXTRA_SKIP = {"csrf_token", "model_name", "website_form_signature", "user_id", "team_id", STUDIO_EXEMPT_FIELD}


def int_application_extras(env, params):
    """Answers the form kept as custom text, such as "If Other, please describe".

    Real lead fields are already on the record. Files are on the Documents tab.
    """
    fields = env["crm.lead"]._fields
    extras = []
    for key, value in params.items():
        if key in fields or key in APPLICATION_EXTRA_SKIP or hasattr(value, "read"):
            continue
        if isinstance(value, (list, tuple)):
            continue
        text = str(value or "").strip()
        if not text or text.isdigit() or text.lower() in {"false", "undefined", "on"}:
            continue
        extras.append((key.strip(), text[:2000]))
    return extras


class IntTaxExemptionForm(WebsiteForm):

    @http.route()
    def website_form(self, model_name, **kwargs):
        application = model_name == "crm.lead" and APPLICATION_MARKER in request.params
        if model_name == "crm.lead":
            error = int_tax_exemption_error(request.env, request.params)
            if error:
                return json.dumps({"error": error})
        if application:
            # The automatic notice only says a lead was created. The summary below replaces it.
            request.update_env(context=dict(request.env.context, mail_create_nolog=True))
        res = super().website_form(model_name, **kwargs)
        if application:
            lead_id = int_form_record_id(res)
            if lead_id:
                # The thank-you page offers this applicant an account, filled in from the lead.
                request.session[APPLICATION_SESSION_KEY] = lead_id
                lead = request.env["crm.lead"].sudo().browse(lead_id).exists()
                if lead:
                    lead._int_notify_application(int_application_extras(request.env, request.params))
        return res

    def insert_attachment(self, model_sudo, id_record, files):
        """Put each form upload on the lead's Documents tab, labelled by its form field."""
        is_lead = model_sudo.model == "crm.lead"
        field_labels = [getattr(file, "field_name", "") for file in files] if is_lead else []
        res = super().insert_attachment(model_sudo, id_record, files)
        if is_lead and files:
            int_documents_from_form(model_sudo.env, id_record, field_labels)
        return res


def int_documents_from_form(env, lead_id, field_labels):
    """Create a lead document for each attachment the form just added, in upload order.

    Odoo creates one attachment per uploaded file, in the order of ``files``, so the
    lead's new attachments line up with the field each file came from.
    """
    lead = env["crm.lead"].sudo().browse(lead_id).exists()
    if not lead:
        return
    Document = env["int.lead.document"].sudo().with_context(int_document_no_log=True)
    taken = Document.search([("lead_id", "=", lead.id)]).attachment_id
    attachments = env["ir.attachment"].sudo().search([
        ("res_model", "=", "crm.lead"),
        ("res_id", "=", lead.id),
        ("id", "not in", taken.ids),
    ], order="id")
    Label = env["int.lead.document.label"].sudo()
    for attachment, field_label in zip(attachments, field_labels):
        Document.create({
            "lead_id": lead.id,
            "label_id": Label._int_for_form_field(field_label).id,
            "attachment_id": attachment.id,
        })


class IntDealerApplication(http.Controller):

    @http.route(THANKS_PAGE, type="http", auth="public", website=True, sitemap=False)
    def int_dealer_application_thanks(self, **kwargs):
        """After the dealer application: thanks, and an account for anyone not signed in.

        The account is a normal retail login; Create Dealer Account finds it by email and
        turns on dealer pricing when the application is approved.
        """
        user = request.env.user
        lead = request.env["crm.lead"].sudo().browse(request.session.get(APPLICATION_SESSION_KEY) or 0).exists()
        email = (lead.email_from or "").strip() if lead else ""
        name = (lead.contact_name or lead.partner_name or "").strip() if lead else ""
        Users = request.env["res.users"].sudo()
        has_login = bool(email) and bool(Users.with_context(active_test=False).search_count(
            Users._get_login_domain(email), limit=1,
        ))
        query = {"redirect": "/my-portal"}
        if email:
            query["login"] = email
        if name:
            query["name"] = name
        return request.render("int_crm_customizations.dealer_application_thanks", {
            "int_public": user._is_public(),
            "int_has_login": has_login,
            "int_signup_enabled": Users._get_signup_invitation_scope() == "b2c",
            "int_signup_url": "/web/signup?" + urlencode(query),
            "int_login_url": "/web/login?" + urlencode({k: v for k, v in query.items() if k != "name"}),
        })
