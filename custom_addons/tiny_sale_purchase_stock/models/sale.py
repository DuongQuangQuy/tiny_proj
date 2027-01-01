from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # Khách của đơn gốc ở công ty thương mại. Người dùng chỉ thuộc công ty sản xuất vẫn phải tìm được theo khách này.
    origin_partner_id = fields.Many2one(
        'res.partner', string='Trading Company Customer', compute='_compute_origin_partner_id', store=True,
        compute_sudo=True, index='btree_not_null', bypass_search_access=True)

    @api.depends('purchase_multi_origin')
    def _compute_origin_partner_id(self):
        """SO công ty sản xuất -> PO công ty thương mại (purchase_multi_origin) -> SO gốc -> khách.
        PO tạo tay không có SO gốc thì để trống."""
        purchases = self.env['purchase.order'].search([
            ('name', 'in', [name for name in self.mapped('purchase_multi_origin') if name]),
            ('company_id.is_service', '=', True),
        ])
        partners = {}
        for purchase in purchases:
            sale_orders = purchase._get_sale_orders().filtered(lambda so: so.company_id == purchase.company_id)
            partners.setdefault(purchase.name, sale_orders[:1].partner_id)
        for order in self:
            order.origin_partner_id = partners.get(order.purchase_multi_origin, False)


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
