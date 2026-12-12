from odoo import fields, models


class StockLot(models.Model):
    _inherit = "stock.lot"

    int_vrm_portal_id = fields.Char(string="VRM Portal ID", copy=False)
    int_openpaygo_starting_code = fields.Char(string="OpenPAYGO Starting Code", copy=False)
    int_payg_hmac = fields.Char(string="PAYG-HMAC Private Key", copy=False)
    int_openpaygo_private_key = fields.Char(string="OpenPAYGO Private Key", copy=False)
