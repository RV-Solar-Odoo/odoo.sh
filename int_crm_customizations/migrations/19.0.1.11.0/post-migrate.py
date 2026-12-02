import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # Dealers who already have a portal login: put the business license and exemption
    # certificate from their application into Certificates, as Create Dealer Account now does.
    env = api.Environment(cr, SUPERUSER_ID, {})
    labels = env["int.lead.document.label"]._int_by_code("business_license") | env["int.lead.document.label"]._int_by_code("tax_certificate")
    documents = env["int.lead.document"].search([("label_id", "in", labels.ids)])
    leads = documents.lead_id.filtered("partner_id").sorted("id", reverse=True)
    for lead in leads:
        commercial = lead.partner_id.commercial_partner_id
        family = commercial | commercial.child_ids
        if not family.with_context(active_test=False).user_ids.filtered(lambda user: user.share and user.active):
            continue
        company = lead.company_id or commercial.company_id or env.company
        made = lead._int_documents_to_certificates(commercial, company)
        if made:
            _logger.info("Mapped %s application file(s) of lead %s to certificates", len(made), lead.id)
