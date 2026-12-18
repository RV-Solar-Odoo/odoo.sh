from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

RAW_EMAIL = """Return-Path: <{email}>
To: {to}
From: {sender}
Subject: {subject}
Message-ID: <{msg_id}@reply.example.com>
{extra}Date: Thu, 17 Dec 2026 18:13:54 +0000
MIME-Version: 1.0
Content-Type: text/plain; charset="utf-8"
Content-Transfer-Encoding: 8bit

{body}
"""


@tagged("post_install", "-at_install")
class TestTicketReplies(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "Ticket Reply Test Co"})
        cls.env.user.write({"company_ids": [Command.link(cls.company.id)]})
        cls.team = cls.env["helpdesk.team"].create({
            "name": "Reply Test Team",
            "company_id": cls.company.id,
        })
        cls.customer = cls.env["res.partner"].create({
            "name": "Reply Customer",
            "email": "reply-customer@example.com",
        })
        cls.ticket = cls.env["helpdesk.ticket"].with_company(cls.company).create({
            "name": "[Part Request] Victron \u2013 Widget",
            "team_id": cls.team.id,
            "partner_id": cls.customer.id,
            "partner_email": cls.customer.email,
            "company_id": cls.company.id,
        })
        cls._count = 0

    def _receive(self, subject, sender, body, extra=""):
        type(self)._count += 1
        raw = RAW_EMAIL.format(
            email=sender.split("<")[-1].rstrip(">"),
            to="nobody-help-replies@example.com",
            sender=sender,
            subject=subject,
            msg_id=f"ticket-reply-test-{self._count}",
            extra=extra,
            body=body,
        )
        self.env["mail.thread"].sudo().message_process("helpdesk.ticket", raw)

    def _posted(self, ticket, text):
        return ticket.message_ids.filtered(lambda message: text in (message.body or ""))

    def _new_tickets(self):
        return self.env["helpdesk.ticket"].search([("id", ">", self.ticket.id)])

    def test_reply_without_headers_posts_on_the_ticket(self):
        # Outlook on a phone sent the reply with no In-Reply-To or References.
        self._receive(
            "Re: [Part Request] Victron \u2013 Widget",
            '"Casey S" <reply-customer@example.com>',
            "Thanks, no headers",
        )
        self.assertTrue(self._posted(self.ticket, "Thanks, no headers"))
        self.assertFalse(self._new_tickets())

    def test_reply_with_the_ticket_reference_in_the_subject(self):
        self._receive(
            f"RE: Ticket Closed - Reference {self.ticket.ticket_ref}",
            "reply-customer@example.com",
            "Reopen please",
        )
        self.assertTrue(self._posted(self.ticket, "Reopen please"))
        self.assertFalse(self._new_tickets())

    def test_a_stranger_cannot_reply_by_copying_the_subject(self):
        self._receive(
            "Re: [Part Request] Victron \u2013 Widget",
            "someone-else@example.com",
            "Not the customer",
        )
        self.assertFalse(self._posted(self.ticket, "Not the customer"))
        self.assertTrue(self._new_tickets())

    def test_a_new_email_with_the_same_subject_is_not_a_reply(self):
        self._receive(
            "[Part Request] Victron \u2013 Widget",
            "reply-customer@example.com",
            "Fresh email, no Re",
        )
        self.assertFalse(self._posted(self.ticket, "Fresh email, no Re"))
        self.assertTrue(self._new_tickets())

    def test_reply_with_headers_still_posts_on_the_ticket(self):
        message = self.ticket.message_post(body="Staff answer", message_type="comment")
        self._receive(
            "Re: something else entirely",
            "reply-customer@example.com",
            "Reply by headers",
            extra=f"In-Reply-To: {message.message_id}\nReferences: {message.message_id}\n",
        )
        self.assertTrue(self._posted(self.ticket, "Reply by headers"))
        self.assertFalse(self._new_tickets())

    def test_customer_message_reply_to_is_named_after_the_team(self):
        reply_to = self.ticket._notify_get_reply_to(author_id=self.customer.id)[self.ticket.id]
        self.assertNotIn("Reply Customer", reply_to)
        self.assertIn("Reply Test Team", reply_to)

    def test_staff_message_reply_to_keeps_the_staff_name(self):
        staff = self.env.user
        self.assertTrue(staff._is_internal())
        reply_to = self.ticket._notify_get_reply_to(author_id=staff.partner_id.id)[self.ticket.id]
        self.assertIn(staff.name, reply_to)
        self.assertNotIn("Reply Test Team", reply_to)

    def test_staff_who_is_the_customer_gets_the_team_name(self):
        staff = self.env.user
        ticket = self.env["helpdesk.ticket"].with_company(self.company).create({
            "name": "Staff testing the form",
            "team_id": self.team.id,
            "partner_id": staff.partner_id.id,
            "company_id": self.company.id,
        })
        reply_to = ticket._notify_get_reply_to(author_id=staff.partner_id.id)[ticket.id]
        self.assertIn("Reply Test Team", reply_to)

    def test_team_alias_reply_to_is_named_after_the_team(self):
        alias_team = self.env["helpdesk.team"].create({
            "name": "Alias Reply Team",
            "company_id": self.company.id,
            "use_alias": True,
            "alias_name": "alias-reply-team-test",
        })
        if not alias_team.alias_email:
            self.skipTest("No alias domain in this database.")
        ticket = self.env["helpdesk.ticket"].with_company(self.company).create({
            "name": "Alias team ticket",
            "team_id": alias_team.id,
            "partner_id": self.customer.id,
            "company_id": self.company.id,
        })
        reply_to = ticket._notify_get_reply_to(author_id=self.customer.id)[ticket.id]
        self.assertIn("Alias Reply Team", reply_to)
        self.assertNotIn("Reply Customer", reply_to)
