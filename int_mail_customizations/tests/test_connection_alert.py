from odoo import fields
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.int_mail_customizations.models.connection_alert import SUMMARY
from odoo.addons.int_mail_customizations.models.res_users import ALERT_PARAM, GRANT_LOGIN


@tagged("post_install", "-at_install")
class TestConnectionAlert(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.grant = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Connection Alert",
            "login": "connection-alert@example.com",
            "email": "connection-alert@example.com",
            "company_id": cls.env.company.id,
            "company_ids": [Command.set([cls.env.company.id])],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
        })
        cls.env["ir.config_parameter"].sudo().set_param(ALERT_PARAM, str(cls.grant.id))
        cls.inbox = cls.env["fetchmail.server"].create({
            "name": "Office inbox",
            "server_type": "imap",
            "server": "imap.example.com",
            "user": "inbox@example.com",
            "password": "secret-pass",
        })
        cls.outgoing = cls.env["ir.mail_server"].create({
            "name": "Office outgoing",
            "smtp_host": "smtp.example.com",
            "smtp_pass": "secret-smtp",
        })

    def test_incoming_failure_opens_one_todo_for_the_chosen_person(self):
        self.inbox.write({
            "error_date": fields.Datetime.now(),
            "error_message": "Login failed for secret-pass",
        })
        activity = self.inbox.activity_ids
        self.assertEqual(activity.user_id, self.grant)
        self.assertEqual(activity.summary, SUMMARY)
        self.assertIn("Office inbox lost its connection", activity.note)
        self.assertIn("Login failed", activity.note)
        self.assertNotIn("secret-pass", activity.note)

        self.inbox.write({"error_date": False, "error_message": False})
        self.assertEqual(len(self.inbox.activity_ids), 1)
        self.inbox.write({
            "error_date": fields.Datetime.now(),
            "error_message": "timed out",
        })
        self.assertEqual(len(self.inbox.activity_ids), 1)

    def test_a_finished_todo_is_replaced_by_the_next_outage(self):
        self.inbox.write({"error_date": fields.Datetime.now(), "error_message": "down"})
        self.inbox.activity_ids.action_feedback(feedback="Reconnected")
        self.assertFalse(self.inbox.activity_ids)
        self.inbox.write({"error_date": False})
        self.inbox.write({"error_date": fields.Datetime.now(), "error_message": "down again"})
        self.assertEqual(len(self.inbox.activity_ids), 1)
        self.assertIn("down again", self.inbox.activity_ids.note)

    def test_outgoing_failure_opens_a_todo_and_a_connection_test_does_not(self):
        self.outgoing._int_queue_connection_alert("535 auth secret-smtp")
        activity = self.outgoing.activity_ids
        self.assertEqual(activity.user_id, self.grant)
        self.assertIn("Office outgoing lost its connection", activity.note)
        self.assertNotIn("secret-smtp", activity.note)

        self.outgoing.with_context(int_mail_connection_test=True)._int_queue_connection_alert("nope")
        self.assertEqual(len(self.outgoing.activity_ids), 1)

    def test_empty_setting_uses_grants_login(self):
        self.env["ir.config_parameter"].sudo().set_param(ALERT_PARAM, "")
        user = self.env["res.users"].search([
            ("login", "=", GRANT_LOGIN),
            ("share", "=", False),
        ], limit=1)
        if not user:
            user = self.env["res.users"].with_context(no_reset_password=True).create({
                "name": "Grant",
                "login": GRANT_LOGIN,
                "email": GRANT_LOGIN,
                "company_id": self.env.company.id,
                "company_ids": [Command.set([self.env.company.id])],
                "group_ids": [Command.set([self.env.ref("base.group_user").id])],
            })
        self.assertEqual(self.env["res.users"]._int_mail_alert_user(), user)
