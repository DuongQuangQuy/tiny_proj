from odoo import api, models


class StockRule(models.Model):
    _inherit = 'stock.rule'

    @api.model
    def _get_procurements_to_merge_groupby(self, procurement):
        """Công ty thương mại: mỗi dòng SO là một dòng PO riêng. Các dòng dùng chung sản phẩm nhưng khác vải, số đo,
        họa tiết, gộp lại thì SO và lệnh của công ty sản xuất mất thông tin của từng dòng."""
        sale_line_id = procurement.company_id.is_service and procurement.values.get('sale_line_id')
        return sale_line_id, super()._get_procurements_to_merge_groupby(procurement)
