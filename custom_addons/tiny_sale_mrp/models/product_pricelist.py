from odoo import fields, models


class ProductPricelist(models.Model):
    _inherit = "product.pricelist"

    pricelist_type = fields.Selection(
        [('wholesale', 'Wholesale'), ('global', 'Global'), ('local', 'Local')],
        string='Pricelist Type')
