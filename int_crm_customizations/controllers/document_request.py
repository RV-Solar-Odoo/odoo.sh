from odoo import http
from odoo.exceptions import UserError
from odoo.http import request, route

from ..models.dealer_certificate import MAX_DOCUMENT_BYTES


class IntDocumentRequestLink(http.Controller):
    """The private upload link emailed for a document requested from a lead. No sign-in: the
    request id and its token are the key, and the page only ever reaches that one request."""

    def _int_page(self, document, state, error=None):
        return request.render("int_crm_customizations.document_request_upload", {
            "int_request": document,
            "int_state": state,
            "int_error": error or "",
        })

    @route("/dealer-documents/upload/<int:document_id>/<string:token>", type="http", auth="public",
           website=True, methods=["GET", "POST"], sitemap=False)
    def int_document_request_upload(self, document_id, token, **post):
        document = request.env["int.dealer.document"]._int_link_request(document_id, token)
        if not document:
            return self._int_page(document, "invalid")
        state = document._int_link_state()
        if request.httprequest.method != "POST" or state != "open":
            return self._int_page(document, state)
        upload = request.httprequest.files.get("file")
        filename = upload.filename if upload else ""
        content = upload.read(MAX_DOCUMENT_BYTES + 1) if upload else b""
        try:
            with request.env.cr.savepoint():
                document._int_link_upload(filename, content)
        except UserError as exc:
            return self._int_page(document, state, error=str(exc.args[0]))
        return self._int_page(document, "uploaded")
