from odoo import models


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _make_mo_get_domain(self, procurement, bom):
        """Chỉ cộng số lượng vào lệnh của chính dòng SO đó. Dòng khác cùng sản phẩm (khác vải, số đo) có lệnh riêng."""
        domain = super()._make_mo_get_domain(procurement, bom)
        if procurement.values.get('sale_line_id'):
            domain += (('sale_line_id', '=', procurement.values['sale_line_id']),)
        return domain
