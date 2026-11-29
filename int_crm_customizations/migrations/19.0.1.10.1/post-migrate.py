from odoo import SUPERUSER_ID, api

from odoo.addons.int_crm_customizations.models.application_form_cleanup import clean_views


def migrate(cr, version):
    # The first address-block script was saved into the dealer application page by the
    # website editor. Put the form back as the editor built it.
    clean_views(api.Environment(cr, SUPERUSER_ID, {}))
