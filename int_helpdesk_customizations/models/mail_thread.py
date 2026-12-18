import re

from odoo import api, models
from odoo.tools import email_normalize
from odoo.tools.mail import unfold_references

# "Re: ", "RE: ", "Re[2]: ", "AW: " (German), "SV: " (Nordic), "Antw: " (Dutch), repeated.
REPLY_PREFIX = re.compile(r"^\s*(?:(?:re|aw|sv|antw)\s*(?:\[\d+\])?\s*:\s*)+", re.IGNORECASE)
# "(#01380)" as in a ticket's display name, or "Reference 01380" as in Ticket Closed.
TICKET_REF = re.compile(r"\(#\s*([A-Za-z0-9-]+)\s*\)|\breference\s+#?([A-Za-z0-9-]+)", re.IGNORECASE)
# How many same-named tickets to look through for one from the sender.
SUBJECT_MATCH_LIMIT = 20


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    @api.model
    def message_route(self, message, message_dict, model=None, thread_id=None, custom_values=None):
        route = self._int_helpdesk_reply_route(message, message_dict)
        if route:
            self._routing_reset_bounce(message, message_dict)
            return [route]
        return super().message_route(
            message, message_dict, model=model, thread_id=thread_id, custom_values=custom_values,
        )

    @api.model
    def _int_helpdesk_reply_route(self, message, message_dict):
        # Odoo treats a reply sent to another model's alias (info@ creates
        # leads) as a new document. Replies to a ticket belong on the ticket.
        if message_dict.get("is_bounce"):
            return None
        ticket_id = self._int_helpdesk_ticket_from_references(message_dict)
        if ticket_id is False:
            # The reply names a message that is not on a ticket: Odoo routes it.
            return None
        if not ticket_id:
            # Some mail apps (Outlook on phones, for one) send a reply without
            # the In-Reply-To and References headers. Match the subject and sender.
            ticket_id = self._int_helpdesk_ticket_from_subject(message_dict)
        if not ticket_id:
            return None
        user_id = self._mail_find_user_for_gateway(message_dict["email_from"]).id or self.env.uid
        return self._routing_check_route(
            message, message_dict,
            ("helpdesk.ticket", ticket_id, None, user_id, self.env["mail.alias"]),
            raise_exception=False,
        ) or None

    @api.model
    def _int_helpdesk_ticket_from_references(self, message_dict):
        """The ticket a reply's headers point at.

        Returns the ticket id, False when the headers point at a message that is
        not on a ticket, or None when they match no message at all.
        """
        references = message_dict.get("references") or message_dict.get("in_reply_to")
        if not references:
            return None
        refs = [r.strip() for r in unfold_references(references) if "reply_to" not in r][-32:]
        if not refs:
            return None
        parent = self.env["mail.message"].sudo().search(
            [("message_id", "in", refs)], limit=1, order="id desc",
        )
        if not parent:
            return None
        if parent.model != "helpdesk.ticket" or not parent.res_id:
            return False
        return parent.res_id

    @api.model
    def _int_helpdesk_ticket_from_subject(self, message_dict):
        """A ticket of the sender's whose reference or name is in a "Re:" subject.

        Only the ticket's customer (the email on the ticket or its contact) or a
        follower can reply this way, so a stranger cannot write on a ticket by
        copying its subject.
        """
        subject = message_dict.get("subject") or ""
        prefix = REPLY_PREFIX.match(subject)
        if not prefix:
            return None
        sender = email_normalize(message_dict.get("email_from") or "")
        if not sender:
            return None
        Ticket = self.env["helpdesk.ticket"].sudo().with_context(active_test=False)
        ref_match = TICKET_REF.search(subject)
        if ref_match and "ticket_ref" in Ticket._fields:
            ref = ref_match.group(1) or ref_match.group(2)
            tickets = Ticket.search([("ticket_ref", "=", ref)], order="id desc", limit=1)
            ticket = self._int_helpdesk_ticket_of_sender(tickets, sender)
            if ticket:
                return ticket.id
        name = subject[prefix.end():].strip()
        if not name:
            return None
        tickets = Ticket.search([("name", "=", name)], order="id desc", limit=SUBJECT_MATCH_LIMIT)
        ticket = self._int_helpdesk_ticket_of_sender(tickets, sender)
        return ticket.id if ticket else None

    @api.model
    def _int_helpdesk_ticket_of_sender(self, tickets, sender):
        for ticket in tickets:
            emails = {
                email_normalize(ticket.partner_email or ""),
                ticket.partner_id.email_normalized,
                *ticket.message_partner_ids.mapped("email_normalized"),
            }
            if sender in emails:
                return ticket
        return tickets.browse()
