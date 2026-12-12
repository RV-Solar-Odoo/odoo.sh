import logging

from markupsafe import Markup, escape

from odoo import api, models, modules, SUPERUSER_ID
from odoo.modules.registry import Registry

_logger = logging.getLogger(__name__)

SUMMARY = "Email server connection interrupted"
_SECRET_FIELDS = ("password", "smtp_pass")


class IntMailConnectionAlert(models.AbstractModel):
    _name = "int.mail.connection.alert"
    _description = "Email connection alerts"

    def _int_queue_connection_alert(self, reason=""):
        """One open to-do per server. A click on Test Connection does not count.

        The to-do is saved on its own cursor after this transaction commits or
        rolls back, so a dropped SMTP session still leaves the activity behind.
        """
        if self.env.context.get("int_mail_connection_test") or not self:
            return
        pending = [(record.id, record._name, (reason or "").strip()) for record in self]
        if modules.module.current_test:
            for record, (_record_id, _model, text) in zip(self, pending):
                record._int_open_connection_activity(text)
            return

        dbname = self.env.cr.dbname

        def _open():
            try:
                with Registry(dbname).cursor() as cr:
                    env = api.Environment(cr, SUPERUSER_ID, {})
                    for record_id, model, text in pending:
                        env[model].browse(record_id)._int_open_connection_activity(text)
                    cr.commit()
            except Exception:
                _logger.exception("Could not schedule an email connection activity.")

        self.env.cr.postcommit.add(_open)
        self.env.cr.postrollback.add(_open)

    def _int_open_connection_activity(self, reason):
        self.ensure_one()
        if not self.exists():
            return
        user = self.env["res.users"]._int_mail_alert_user()
        if not user:
            _logger.info(
                "Email server %s lost its connection and nobody is set to hear about it.",
                self.display_name,
            )
            return
        summary = self.env._(SUMMARY)
        existing = self.activity_ids.filtered(lambda activity: activity.summary == summary)
        if existing:
            return
        detail = self._int_connection_detail(reason)
        note = Markup("<p>%s</p>") % escape(
            self.env._("%(server)s lost its connection.", server=self.display_name)
        )
        if detail:
            lines = Markup("<br/>").join(escape(line) for line in detail.splitlines())
            note += Markup("<p>%s</p>") % lines
        self.activity_schedule(
            "mail.mail_activity_data_todo",
            summary=summary,
            note=note,
            user_id=user.id,
        )

    def _int_connection_detail(self, reason):
        detail = (reason or "").strip()
        if not detail and "error_message" in self._fields:
            detail = (self.error_message or "").strip()
        secret = self._int_connection_secret()
        if secret and len(secret) >= 4 and secret in detail:
            detail = detail.replace(secret, "••••")
        if len(detail) > 500:
            detail = detail[:500].rstrip() + "…"
        return detail

    def message_post_with_source(self, source_ref, **kwargs):
        """Let Grant mark the to-do done.

        Incoming servers already use ``message_ids`` for fetched mail, so they
        cannot take the mail thread. Completing the to-do only needs this method
        to exist. The server form has no chatter.
        """
        return self.env["mail.message"]

    def _int_connection_secret(self):
        record = self.sudo()
        for name in _SECRET_FIELDS:
            if name in record._fields and record[name]:
                return record[name]
        return ""
