from odoo import models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _get_multi_origin_purchase_order(self):
        """PO công ty thương mại đã sinh ra SO sản xuất này."""
        self.ensure_one()
        purchase_order = self.env['purchase.order']
        if not self.purchase_multi_origin:
            return purchase_order
        return purchase_order.search([
            ('name', '=', self.purchase_multi_origin),
            ('sale_multi_origin', '=', self.name),
            ('company_id.is_service', '=', True),
        ], limit=1)
