from odoo import models

INT_LIST_FIRST_MODELS = ("product.template", "product.product")


class IrActionsActWindow(models.Model):
    _inherit = "ir.actions.act_window"

    def _compute_views(self):
        """Product menus open in list view (Sales, Purchase, Inventory, Manufacturing, POS,
        Website…). Kanban stays one click away in the view switcher.

        ``views`` is computed, never stored, so this covers every product action, including
        ones from apps installed later, and no core action record is changed.
        """
        super()._compute_views()
        for action in self:
            if action.res_model not in INT_LIST_FIRST_MODELS or not action.views:
                continue
            views = list(action.views)
            modes = [mode for _view_id, mode in views]
            if "list" in modes and modes[0] != "list":
                views.insert(0, views.pop(modes.index("list")))
                action.views = views
