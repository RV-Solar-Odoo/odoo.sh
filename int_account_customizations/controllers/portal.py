from collections import OrderedDict

from odoo import _, fields
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.http import request, route

from odoo.addons.account_payment.controllers.payment import PaymentPortal
from odoo.addons.account_payment.controllers.portal import PortalAccount

from ..models.account_move import INT_PAYABLE_TYPES, INT_PORTAL_STATUSES

BATCH_PAY_URL = "/my/invoices/pay"
# Status filters on the invoice list, in dropdown order. The Overdue key is Odoo's own,
# so the My Portal tile link (?filterby=overdue_invoices) lands on it.
STATUS_FILTERS = [
    ("overdue_invoices", "overdue"),
    ("due_now", "due_now"),
    ("unpaid", "unpaid"),
    ("paid", "paid"),
]


def _int_hide_invoices():
    user = request.env.user
    return not user._is_public() and user.share and not user.int_portal_can("view_invoices")


def _int_can_pay():
    user = request.env.user
    return not user._is_public() and user.int_portal_can("make_payments")


def _int_parse_ids(raw):
    """Invoice ids from a query string list, "12-15-18", or both (the list's Pay Selected sends
    one value per tick; the late-fee notice and the reminder emails send "12-15-18").
    Anything else is dropped."""
    if isinstance(raw, str):
        raw = [raw]
    ids = []
    for part in raw or []:
        for value in str(part).replace(",", "-").split("-"):
            value = value.strip()
            if value.isdigit() and int(value) not in ids:
                ids.append(int(value))
    return ids


def _int_batch_invoices(ids):
    """The dealer's own open invoices among ``ids``, on this website's company.

    Searched as the logged-in user, so record rules apply too. Returns an empty
    recordset unless every id is still payable: a paid or foreign id means the
    selection has changed, and nothing is charged.
    """
    Move = request.env["account.move"]
    if not ids or not _int_can_pay():
        return Move
    commercial = request.env.user.partner_id.commercial_partner_id
    website = getattr(request, "website", None)
    company = (website and website.company_id) or request.env.company
    domain = Domain.AND([
        Domain("id", "in", ids),
        Domain("commercial_partner_id", "=", commercial.id),
        Domain("company_id", "=", company.id),
        Domain("move_type", "in", INT_PAYABLE_TYPES),
        Move._int_portal_status_domain("overdue")
        | Move._int_portal_status_domain("due_now")
        | Move._int_portal_status_domain("unpaid"),
    ])
    invoices = Move.search(domain, order="invoice_date_due, id")
    if len(invoices) != len(ids) or len(invoices.currency_id) != 1:
        return Move
    return invoices.sudo()


class PortalAccount(PortalAccount):

    @route(["/my/invoices", "/my/invoices/page/<int:page>"], type="http", auth="user", website=True)
    def portal_my_invoices(self, page=1, date_begin=None, date_end=None, sortby=None, filterby=None, **kw):
        if _int_hide_invoices():
            return request.redirect("/my")
        return super().portal_my_invoices(
            page=page, date_begin=date_begin, date_end=date_end, sortby=sortby, filterby=filterby, **kw,
        )

    @route(["/my/invoices/<int:invoice_id>"], type="http", auth="public", website=True)
    def portal_my_invoice_detail(self, invoice_id, access_token=None, report_type=None, download=False, **kw):
        if _int_hide_invoices():
            return request.redirect("/my")
        return super().portal_my_invoice_detail(
            invoice_id, access_token=access_token, report_type=report_type, download=download, **kw,
        )

    # Invoice list: statuses, status sort and filters

    def _get_account_searchbar_sortings(self):
        sortings = super()._get_account_searchbar_sortings()
        sortings.pop("state", None)
        return {"status": {"label": _("Status"), "order": "invoice_date_due"}, **sortings}

    def _get_account_searchbar_filters(self):
        filters = super()._get_account_searchbar_filters()
        Move = request.env["account.move"]
        labels = dict(INT_PORTAL_STATUSES)
        for key, status in STATUS_FILTERS:
            filters[key] = {"label": labels[status], "domain": Move._int_portal_status_domain(status)}
        return filters

    def _prepare_my_invoices_values(self, page, date_begin, date_end, sortby, filterby, domain=None, url="/my/invoices"):
        sortings = self._get_account_searchbar_sortings()
        filters = self._get_account_searchbar_filters()
        sortby = sortby if sortby in sortings else "status"
        filterby = filterby if filterby in filters else "all"
        values = super()._prepare_my_invoices_values(
            page, date_begin, date_end, sortby, filterby, domain=domain, url=url,
        )
        # Dropdown: All, then the statuses. Odoo's Invoices and Bills filters still work from
        # the My Portal tiles' links, but dealers have no bills, so they aren't listed.
        order = ["all"] + [key for key, _status in STATUS_FILTERS]
        values["searchbar_filters"] = OrderedDict((key, filters[key]) for key in order)
        Move = request.env["account.move"]
        today = fields.Date.context_today(request.env.user)
        if Move.has_access("read"):
            full_domain = Domain(domain or Domain.TRUE) & self._get_invoices_domain() & Domain(filters[filterby]["domain"])
            if date_begin and date_end:
                full_domain &= Domain("create_date", ">", date_begin) & Domain("create_date", "<=", date_end)
            step = self._items_per_page
            order = sortings[sortby]["order"]

            def invoice_page(offset):
                # Searched as the user, so record rules decide which invoices are listed. Each row is
                # then read in sudo, like Odoo's invoice page: the Pay Now check (_has_to_be_paid)
                # reads the invoice's payment transactions, which portal users can't read.
                if sortby == "status":
                    moves = Move.search(full_domain).sorted(lambda move: move._int_portal_sort_key(today))
                    moves = moves[offset:offset + step]
                else:
                    moves = Move.search(full_domain, order=order, limit=step, offset=offset)
                return [move.sudo()._get_invoice_portal_extra_values() for move in moves]

            values["invoices"] = invoice_page
        website = getattr(request, "website", None)
        company = (website and website.company_id) or request.env.company
        user = request.env.user
        values.update({
            # Unpaid late fee: the notice above the list (SPEC decision 79).
            "int_late_fee_notice": user.share and user.partner_id._int_late_fee_notice(company),
            "int_today": today,
            "int_statuses": dict(INT_PORTAL_STATUSES),
            "int_can_pay": _int_can_pay(),
            "int_batch_pay_url": BATCH_PAY_URL,
        })
        return values

    # Pay Selected

    @route(BATCH_PAY_URL, type="http", auth="user", methods=["GET"], website=True, sitemap=False)
    def int_portal_batch_pay(self, invoice_ids=None, **kw):
        """Summary of the ticked invoices and the card form to pay them in one payment."""
        if _int_hide_invoices() or not _int_can_pay():
            return request.redirect("/my")
        raw = request.httprequest.args.getlist("invoice_ids") or invoice_ids
        ids = _int_parse_ids(raw)
        if not ids:
            return request.redirect("/my/invoices")
        invoices = _int_batch_invoices(ids)
        if not invoices:
            return request.render("int_account_customizations.portal_batch_pay_changed", {
                **self._prepare_portal_layout_values(),
                "page_name": "invoice",
                "overdue_invoice_count": 0,
            })
        currency = invoices.currency_id
        total = currency.round(sum(invoices.mapped("amount_residual")))
        today = fields.Date.context_today(request.env.user)
        values = self._prepare_portal_layout_values()
        values.update({
            "page_name": "invoice",
            # Odoo's invoice breadcrumb compares this with 0 to offer "Pay overdue"; it must be set.
            "overdue_invoice_count": 0,
            "int_invoices": invoices,
            "int_today": today,
            "int_statuses": dict(INT_PORTAL_STATUSES),
            "currency": currency,
            "amount": total,
            "payment": {"amount": total},
        })
        values |= self._get_common_page_view_values(
            invoices_data={
                "partner": invoices.commercial_partner_id[:1],
                "company": invoices.company_id,
                "total_amount": total,
                "currency": currency,
                "amount_residual": total,
                "landing_route": "/my/invoices",
                "transaction_route": f"{BATCH_PAY_URL}/transaction/{'-'.join(str(i) for i in invoices.ids)}",
            },
            **kw,
        )
        return request.render("int_account_customizations.portal_batch_pay", values)


class BatchPayPortal(PaymentPortal):

    @route(f"{BATCH_PAY_URL}/transaction/<string:ids>", type="jsonrpc", auth="user", website=True)
    def int_batch_pay_transaction(self, ids, access_token=None, payment_reference=None, **kwargs):
        """One card payment for the selected invoices, each credited its full balance.

        The invoices and the amount are checked again here: if one was paid or changed
        since the summary page opened, nothing is charged.
        """
        invoices = _int_batch_invoices(_int_parse_ids(ids))
        if not invoices:
            raise ValidationError(_(
                "Some of these invoices were paid or changed since you opened this page. "
                "Go back to Invoices and select them again."
            ))
        currency = invoices.currency_id
        total = currency.round(sum(invoices.mapped("amount_residual")))
        if kwargs.get("amount") is not None and currency.compare_amounts(float(kwargs["amount"]), total):
            raise ValidationError(_(
                "The total for these invoices has changed. Refresh the page to see the new total."
            ))
        kwargs["amount"] = total
        self._validate_transaction_kwargs(kwargs)
        company = invoices.company_id
        reference = company.get_next_batch_payment_communication() if len(invoices) > 1 else invoices.name
        return self._process_transaction(
            request.env.user.partner_id.id, currency.id, invoices.ids, reference, **kwargs,
        )
