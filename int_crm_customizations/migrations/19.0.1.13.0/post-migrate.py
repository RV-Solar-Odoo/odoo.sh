import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

STUDIO_APPLICATION_FIELDS = ("x_studio_business_license_number", "x_studio_resale_certificate_number")


def migrate(cr, version):
    """Mark existing dealer applications, and the ones whose dealer account already exists.

    An application is a lead with application documents, a tax exemption claim, or a business
    license or resale number. Its account exists when its contact carries the RVSB Dealer tag.
    Nothing is converted: those leads keep Odoo's Convert to Opportunity button.
    """
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False, "tracking_disable": True})
    Lead = env["crm.lead"]
    domain = ["|", ("int_document_ids", "!=", False), ("x_is_tax_exempt", "=", True)]
    for name in STUDIO_APPLICATION_FIELDS:
        if name in Lead._fields:
            domain = ["|", (name, "!=", False)] + domain
    applications = Lead.search(domain)
    applications.write({"int_is_dealer_application": True})
    category = env["res.partner"]._int_rvsb_dealer_category()
    approved = applications.filtered(
        lambda lead: category in (lead.partner_id.category_id | lead.partner_id.commercial_partner_id.category_id)
    )
    for lead in approved:
        lead.int_dealer_account_on = lead.write_date
    _logger.info("Dealer applications: marked %s, %s with a dealer account.", len(applications), len(approved))
