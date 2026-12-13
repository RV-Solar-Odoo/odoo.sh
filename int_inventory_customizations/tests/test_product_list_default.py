from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestProductListDefault(TransactionCase):
    def _modes(self, action):
        return [mode for _view_id, mode in action.views]

    def test_product_menus_open_in_list(self):
        action = self.env.ref("stock.product_template_action_product")
        self.assertEqual(self._modes(action)[0], "list")
        self.assertIn("kanban", self._modes(action), "Kanban stays in the view switcher.")
        # Actions built from view_ids (as Sales and Purchase do) too.
        Action = self.env["ir.actions.act_window"]
        kanban = self.env.ref("product.product_template_kanban_view")
        built = Action.create({
            "name": "Products", "res_model": "product.template", "view_mode": "kanban,list,form",
            "view_ids": [(0, 0, {"view_mode": "kanban", "view_id": kanban.id}),
                         (0, 0, {"view_mode": "list"}), (0, 0, {"view_mode": "form"})],
        })
        self.assertEqual(self._modes(built), ["list", "kanban", "form"])
        variants = Action.create({"name": "Variants", "res_model": "product.product", "view_mode": "kanban,list,form"})
        self.assertEqual(self._modes(variants), ["list", "kanban", "form"])

    def test_other_models_and_form_only_actions_are_untouched(self):
        Action = self.env["ir.actions.act_window"]
        contacts = Action.create({"name": "Contacts", "res_model": "res.partner", "view_mode": "kanban,list,form"})
        self.assertEqual(self._modes(contacts), ["kanban", "list", "form"])
        form = Action.create({"name": "New", "res_model": "product.template", "view_mode": "form"})
        self.assertEqual(self._modes(form), ["form"])
