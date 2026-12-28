from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    purchase_line_multi_origin_id = fields.Many2one(
        'purchase.order.line', string='Origin Purchase Line', copy=False, readonly=True, index='btree_not_null')

    def _get_multi_origin_purchase_line(self, purchase_order):
        """Dòng PO công ty thương mại đã sinh ra dòng SO sản xuất này.
        Đơn tạo trước khi có `purchase_line_multi_origin_id`: dòng SO được tạo lần lượt theo dòng PO, nên ghép theo
        thứ tự trong các dòng cùng sản phẩm."""
        self.ensure_one()
        if self.purchase_line_multi_origin_id:
            return self.purchase_line_multi_origin_id
        order_lines = self.order_id.order_line
        sale_lines = order_lines.filtered(
            lambda line: line.product_id == self.product_id and not line.purchase_line_multi_origin_id).sorted('id')
        purchase_lines = (purchase_order.order_line - order_lines.purchase_line_multi_origin_id).filtered(
            lambda line: line.product_id == self.product_id).sorted(lambda line: (line.sequence, line.id))
        index = sale_lines.ids.index(self.id)
        return purchase_lines[index:index + 1]
