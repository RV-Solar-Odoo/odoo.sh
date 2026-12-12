import smtplib

from odoo import models
from odoo.exceptions import UserError
from odoo.tools import exception_to_unicode


class IrMailServer(models.Model):
    _inherit = ["ir.mail_server", "mail.activity.mixin", "int.mail.connection.alert"]

    def test_smtp_connection(self, autodetect_max_email_size=False):
        server = self.with_context(int_mail_connection_test=True)
        return super(IrMailServer, server).test_smtp_connection(autodetect_max_email_size)

    def _connect__(self, *args, **kwargs):
        try:
            return super()._connect__(*args, **kwargs)
        except UserError:
            raise
        except Exception as exc:
            self._int_alert_mail_server(kwargs.get("mail_server_id"), exception_to_unicode(exc))
            raise

    def send_email(self, message, *args, **kwargs):
        try:
            return super().send_email(message, *args, **kwargs)
        except smtplib.SMTPServerDisconnected as exc:
            server_id = kwargs.get("mail_server_id")
            if server_id is None and args:
                server_id = args[0]
            self._int_alert_mail_server(server_id, exception_to_unicode(exc))
            raise

    def _int_alert_mail_server(self, server_id, reason):
        if server_id:
            server = self.browse(server_id).exists()
        elif len(self) == 1:
            server = self
        else:
            server = self.browse()
        if len(server) == 1:
            server._int_queue_connection_alert(reason)
