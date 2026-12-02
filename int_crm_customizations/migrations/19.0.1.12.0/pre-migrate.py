from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # The request email is in a noupdate block and changed for the upload link: drop the old
    # copy so the module update loads the new one.
    env = api.Environment(cr, SUPERUSER_ID, {})
    template = env.ref("int_crm_customizations.mail_dealer_document_request", raise_if_not_found=False)
    if template:
        template.unlink()
