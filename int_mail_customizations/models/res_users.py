from odoo import api, models

ALERT_PARAM = "int_mail.connection_user_id"
GRANT_LOGIN = "gneubek@gmail.com"


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _int_mail_alert_user(self):
        """Who should hear that an email server lost its connection.

        The person chosen in Settings wins. An empty setting uses Grant's login.
        """
        param = self.env["ir.config_parameter"].sudo().get_param(ALERT_PARAM)
        try:
            user_id = int(param or 0)
        except (TypeError, ValueError):
            user_id = 0
        user = self.browse(user_id).exists()
        if user and user.active and not user.share:
            return user
        return self.search([
            ("login", "=", GRANT_LOGIN),
            ("share", "=", False),
            ("active", "=", True),
        ], limit=1)

    @api.model
    def _int_mail_assign_default_recipient(self):
        param = self.env["ir.config_parameter"].sudo()
        if param.get_param(ALERT_PARAM):
            return
        user = self._int_mail_alert_user()
        if user:
            param.set_param(ALERT_PARAM, str(user.id))
