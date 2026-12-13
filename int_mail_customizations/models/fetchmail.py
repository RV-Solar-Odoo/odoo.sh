from odoo import models


class FetchmailServer(models.Model):
    _inherit = ["fetchmail.server", "mail.activity.mixin", "int.mail.connection.alert"]

    def write(self, vals):
        newly_down = self.browse()
        if vals.get("error_date"):
            newly_down = self.filtered(lambda server: not server.error_date)
        result = super().write(vals)
        newly_down._int_queue_connection_alert()
        return result
