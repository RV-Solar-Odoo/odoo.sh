import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Catch-up to-dos for uploads already waiting on staff when review moved to the lead.

    Certificates in Pending Review, Other Documents marked New and unreviewed replacement
    application files each get a to-do on the dealer's lead (or contact), routed as new uploads
    are. One that already has an open to-do is left alone, and no chatter notes are posted.
    Needs Details certificates are waiting on the dealer, so they are skipped.
    """
    env = api.Environment(cr, SUPERUSER_ID, {"tracking_disable": True, "mail_notrack": True})
    todo = env.ref("mail.mail_activity_data_todo")

    def has_open_todo(record):
        return bool(record.activity_ids.filtered(lambda act: act.activity_type_id == todo))

    def schedule(partner, company, summary, note, lead=None):
        commercial = partner.commercial_partner_id
        lead = lead or commercial._int_dealer_main_lead(company)
        reviewer = commercial._int_document_reviewer(company, lead)
        target = lead or commercial
        if not reviewer or not target:
            return env["mail.activity"]
        return target.activity_schedule("mail.mail_activity_data_todo", user_id=reviewer.id, summary=summary, note=note)

    made = skipped = 0
    for cert in env["int.dealer.certificate"].search([("status", "=", "pending_review")]):
        if has_open_todo(cert) or cert.int_review_activity_id.filtered("active"):
            skipped += 1
            continue
        cert.int_review_activity_id = schedule(
            cert.partner_id, cert.company_id,
            env._("Review dealer certificate: %(cert)s", cert=cert.display_name),
            env._("The dealer certificate %(cert)s is waiting for review. Open the Documents tab, then Review.",
                  cert=cert.display_name),
        )
        made += bool(cert.int_review_activity_id)

    for document in env["int.dealer.document"].search([("status", "=", "received")]):
        if has_open_todo(document) or document.int_review_activity_id.filtered("active"):
            skipped += 1
            continue
        company = document.company_id or document.lead_id.company_id or env.company
        document.int_review_activity_id = schedule(
            document.partner_id, company,
            env._("New dealer document: %(name)s", name=document.name),
            env._("%(name)s (%(file)s) is waiting for review. Open the Documents tab, then Mark Reviewed.",
                  name=document.name, file=document.file_name),
            lead=document.lead_id,
        )
        made += bool(document.int_review_activity_id)

    replacements = env["int.lead.document"].search([("int_replaces_id", "!=", False), ("reviewed", "=", False)])
    for document in replacements:
        lead = document.lead_id
        open_todos = lead.activity_ids.filtered(
            lambda act: act.activity_type_id == todo and document.label_id.name in (act.summary or "")
        )
        if open_todos or document.int_review_activity_id.filtered("active"):
            skipped += 1
            continue
        document.int_review_activity_id = schedule(
            lead.partner_id, lead.company_id or env.company,
            env._("Review replaced document: %(label)s", label=document.label_id.name),
            env._("%(file)s replaced an application file under %(label)s and is waiting for review.",
                  file=document.name, label=document.label_id.name),
            lead=lead,
        )
        made += bool(document.int_review_activity_id)

    _logger.info("Dealer document review: %s catch-up to-dos made, %s already had one.", made, skipped)
