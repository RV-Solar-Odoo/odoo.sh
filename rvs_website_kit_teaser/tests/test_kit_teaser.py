import re

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestKitTeaser(TransactionCase):

    def test_snippet_renders_all_steps(self):
        html = str(self.env["ir.qweb"]._render("rvs_website_kit_teaser.s_kit_builder_teaser"))
        self.assertEqual(len(re.findall(r'class="kt-step"', html)), 7)
        for step in range(1, 8):
            self.assertIn(f'data-kt-index="{step}"', html)
        self.assertIn("Build Your Kit", html)
        # The grid must not be the .container: Odoo's clearfix boxes on "#wrap .container"
        # would take its first cells.
        self.assertNotIn('class="container kt-grid"', html)
        self.assertIn('<div class="kt-grid">', html)
        # Every part and line belongs to a step that exists.
        for step in re.findall(r'data-kt-from="(\d+)"', html):
            self.assertIn(int(step), range(2, 8))

    def test_snippet_in_builder_panel(self):
        arch = self.env.ref("website.snippets").get_combined_arch()
        self.assertIn('t-snippet="rvs_website_kit_teaser.s_kit_builder_teaser"', arch)
