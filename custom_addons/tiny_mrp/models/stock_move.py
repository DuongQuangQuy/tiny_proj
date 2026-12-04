from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    # Dấu tích dòng NVL vải lót: tự tích theo danh mục sản phẩm (NVL vải lót), cho phép sửa tay
    is_lining = fields.Boolean(string='Lining Fabric', compute='_compute_is_lining', store=True, readonly=False)

    @api.depends('product_id')
    def _compute_is_lining(self):
        for move in self:
            move.is_lining = move.product_id.categ_id.is_lining

    def _get_portal_stock_qty(self):
        """(tồn thực tế, còn khả dụng) của NVL trong kho của lệnh sản xuất, theo đơn vị của sản phẩm.
        Còn khả dụng = tồn thực tế - đã giữ hàng (mọi phiếu, kể cả lệnh này)."""
        self.ensure_one()
        production = self.raw_material_production_id
        warehouse = (production.picking_type_id or self.picking_type_id).warehouse_id
        product = self.product_id.with_company(self.company_id).with_context(warehouse_id=warehouse.id or False)
        return product.qty_available, product.free_qty

    def _check_portal_free_qty(self, added_qty, uom):
        """Kho nhập thêm chi tiết trên portal: phần tăng thêm (added_qty theo uom) không được vượt tồn khả dụng,
        thiếu thì phải tạo yêu cầu phê duyệt."""
        self.ensure_one()
        product_uom = self.product_id.uom_id
        added = uom._compute_quantity(added_qty, product_uom)
        free = self._get_portal_stock_qty()[1]
        if float_compare(added, max(free, 0.0), precision_rounding=product_uom.rounding) > 0:
            raise UserError(_(
                'The quantity %(qty)s %(uom)s exceeds the available stock of %(product)s: %(free)s %(uom)s '
                '(on hand minus reserved). Please create an approval request for the missing quantity.',
                qty='%g' % added, free='%g' % max(free, 0.0), uom=product_uom.name,
                product=self.product_id.display_name))
