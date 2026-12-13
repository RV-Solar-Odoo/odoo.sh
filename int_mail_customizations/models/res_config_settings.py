from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    int_mail_connection_user_id = fields.Many2one(
        "res.users",
        string="Connection alerts",
        domain="[('share', '=', False)]",
        config_parameter="int_mail.connection_user_id",
        help="Receives a to-do when an incoming or outgoing email server loses its connection. "
             "Leave empty to notify Grant.",
    )
