from odoo import api, fields, models, _
from odoo.exceptions import UserError


class ApprovalProductLine(models.Model):
    _inherit = 'approval.product.line'

    stock_move_id = fields.Many2one('stock.move', string='Stock Adjustment', readonly=True, copy=False,
                                    index='btree_not_null')

    @api.depends('approval_request_id.approval_type', 'product_uom_id', 'quantity')
    def _compute_po_uom_qty(self):
        # Core chỉ tính cho loại 'purchase'. Nhà cung cấp (seller_id) chọn theo số lượng này.
        purchase_lines = self.filtered(
            lambda line: line.approval_request_id.approval_type == 'mrp_stock' and line.product_id)
        super(ApprovalProductLine, self - purchase_lines)._compute_po_uom_qty()
        for line in purchase_lines:
            line.po_uom_qty = line._get_product_uom_qty()

    def _get_product_uom_qty(self):
        """Số lượng yêu cầu, quy về đơn vị của sản phẩm."""
        self.ensure_one()
        uom = self.product_uom_id or self.product_id.uom_id
        return uom._compute_quantity(self.quantity, self.product_id.uom_id)

    def _get_purchase_seller(self):
        """Nhà cung cấp trên dòng; trống thì lấy theo sản phẩm, không đủ số lượng tối thiểu vẫn lấy."""
        self.ensure_one()
        if self.seller_id:
            return self.seller_id
        product = self.product_id.with_company(self.company_id)
        return (
            product._select_seller(quantity=self.po_uom_qty, uom_id=product.uom_id)
            or product._select_seller(quantity=None, uom_id=product.uom_id)
        )

    def _check_approval_products(self):
        """Dòng phải có sản phẩm và số lượng thì mới tạo được chứng từ."""
        if any(not line.product_id for line in self):
            raise UserError(_('You must select a product for each line of requested products.'))
        if any(line.quantity <= 0 for line in self):
            raise UserError(_('The quantity must be greater than 0.'))

    def _get_replenishment_quant(self, location):
        """Quant có sẵn để cộng thêm tồn. Trống nghĩa là tồn kho sẽ có dòng mới ở vị trí kho chính.
        Hàng theo lô: chỉ cộng vào lô khi đang có đúng một lô, không tự đoán lô; hàng theo serial thì không cộng vào serial."""
        self.ensure_one()
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_id.id),
            ('location_id', 'child_of', location.id),
            ('location_id.usage', '=', 'internal'),
            ('owner_id', '=', False),
            ('package_id', '=', False),
        ])
        if self.product_id.tracking != 'none':
            no_lot_quants = quants.filtered(lambda quant: not quant.lot_id)
            if no_lot_quants or self.product_id.tracking == 'serial' or len(quants.lot_id) != 1:
                quants = no_lot_quants
        # Nhiều vị trí: ưu tiên nơi đang có nhiều hàng nhất
        return quants.sorted('quantity', reverse=True)[:1]

    def _add_stock(self):
        """Cộng số lượng của dòng vào tồn kho bằng dịch chuyển điều chỉnh tồn (như Kiểm kê của core, nhưng chỉ
        phần cộng thêm). Dịch chuyển tự cập nhật quant có sẵn hoặc tạo quant mới."""
        self.ensure_one()
        warehouse = self.warehouse_id or self.env['stock.warehouse'].search(
            [('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            raise UserError(_('No warehouse is configured for company %s.', self.company_id.display_name))
        product = self.product_id.with_company(self.company_id)
        Quant = self.env['stock.quant']
        quant = self._get_replenishment_quant(warehouse.lot_stock_id) or Quant.new({
            'product_id': product.id,
            'location_id': warehouse.lot_stock_id.id,
        })
        move_vals = quant.with_context(
            inventory_name=_('Replenishment approval: %s', self.approval_request_id.name),
        )._get_inventory_move_values(
            self._get_product_uom_qty(), product.property_stock_inventory, quant.location_id)
        move = self.env['stock.move'].create(move_vals)
        move._action_done()
        # Hàng mới có thể giữ ngay cho các phiếu đang chờ, như khi áp dụng kiểm kê
        move._trigger_assign()
        self.stock_move_id = move
