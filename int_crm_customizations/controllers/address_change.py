
from odoo import http
from odoo.exceptions import UserError
from odoo.http import request, route


class IntAddressChange(http.Controller):
    """Request an Address Change (SPEC decision 75): dealers can't edit the business address on
    file; they send the new one here and staff apply it."""

    def _int_values(self, error=None, sent=False, form=None):
        user = request.env.user
        commercial = user.partner_id.commercial_partner_id.sudo()
        form = form or {}
        country_id = int(form.get("country_id") or 0) or commercial.country_id.id
        country = request.env["res.country"].sudo().browse(country_id).exists()
        pending = request.env["int.address.change.request"].sudo().search([
            ("partner_id", "=", commercial.id), ("status", "=", "pending"),
        ], limit=1)
        return {
            "page_name": "int_address_change",
            "commercial": commercial,
            "on_file": commercial._display_address(without_company=True).strip(),
            "pending": pending,
            "countries": request.env["res.country"].sudo().search([]),
            "country": country,
            "states": country.state_ids if country else request.env["res.country.state"],
            "form": form,
            "int_can_request": user.int_portal_can("manage_addresses"),
            "int_error": error,
            "int_sent": sent,
        }

    def _int_allowed(self):
        user = request.env.user
        if user._is_public() or not user.share:
            return False
        return user.partner_id.commercial_partner_id._int_address_locked()

    @route("/my/address/change", type="http", auth="user", website=True, methods=["GET"])
    def int_address_change(self, **kwargs):
        if not self._int_allowed():
            return request.redirect("/my/account")
        return request.render(
            "int_crm_customizations.portal_address_change",
            self._int_values(error=kwargs.get("error"), sent=kwargs.get("sent") == "1"),
        )

    @route("/my/address/change", type="http", auth="user", website=True, methods=["POST"])
    def int_address_change_submit(self, **post):
        if not self._int_allowed():
            return request.redirect("/my/account")
        try:
            request.env["int.address.change.request"]._int_submit(
                request.env.user,
                request.website.company_id or request.env.company,
                {key: post.get(key) for key in ("street", "street2", "city", "zip", "state_id", "country_id")},
                note=post.get("note") or "",
            )
        except (UserError, ValueError) as exc:
            message = exc.args[0] if isinstance(exc, UserError) else "Check the address and try again."
            return request.render(
                "int_crm_customizations.portal_address_change",
                self._int_values(error=message, form=post),
            )
        return request.redirect("/my/address/change?sent=1")
