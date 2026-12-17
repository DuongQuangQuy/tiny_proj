from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang


class ApprovalRequest(models.Model):
    _inherit = 'approval.request'

    stock_move_count = fields.Integer(compute='_compute_stock_move_count')

    @api.depends('product_line_ids.stock_move_id')
    def _compute_stock_move_count(self):
        for request in self:
            request.stock_move_count = len(request.product_line_ids.stock_move_id)

    # ------------------------------------------------------------
    # Duyệt xong -> tạo chứng từ
    # ------------------------------------------------------------

    def action_approve(self, approver=None):
        waiting = self.filtered(lambda request: request.request_status != 'approved')
        res = super().action_approve(approver)
        waiting._create_mrp_approval_documents()
        return res

    def _action_force_approval(self):
        waiting = self.filtered(lambda request: request.request_status != 'approved')
        res = super()._action_force_approval()
        waiting._create_mrp_approval_documents()
        return res

    def _create_mrp_approval_documents(self):
        """Phiếu vừa được duyệt đủ người: mua hàng thì tạo PO nháp, bổ sung hàng thì cộng tồn kho.
        Lỗi (vd. sản phẩm chưa có nhà cung cấp) thì chặn luôn việc duyệt để không có phiếu đã duyệt mà thiếu chứng từ.
        sudo: người duyệt không nhất thiết có quyền Mua hàng hoặc Kho."""
        for request in self.filtered(lambda request: request.request_status == 'approved'):
            request = request.sudo().with_company(request.company_id)
            if request.approval_type == 'mrp_stock':
                request.product_line_ids._check_approval_products()
                request.action_create_purchase_orders()
            elif request.approval_type == 'mrp_replenishment':
                request.product_line_ids._check_approval_products()
                request._add_replenishment_stock()

    def _create_purchase_orders(self):
        """Phiếu mua hàng: mỗi nhà cung cấp một PO nháp riêng của phiếu, mỗi dòng phiếu một dòng PO.
        Không gộp vào PO nháp có sẵn như core để dễ truy vết."""
        if self.approval_type != 'mrp_stock':
            return super()._create_purchase_orders()
        sellers = {line: line._get_purchase_seller() for line in self.product_line_ids}
        missing = self.product_line_ids.filtered(lambda line: not sellers[line])
        if missing:
            raise UserError(_(
                'Please set a vendor on these products before approving: %s',
                ', '.join(missing.product_id.mapped('display_name'))))
        orders = {}
        for line in self.product_line_ids:
            seller = sellers[line]
            line.seller_id = seller
            vendor = seller.partner_id
            key = (vendor, seller.currency_id, line.warehouse_id)
            if key not in orders:
                orders[key] = self.env['purchase.order'].create(line._get_purchase_order_values(vendor))
            order = orders[key]
            # Giữ đơn vị của phiếu: core so số lượng dòng PO với dòng phiếu khi hủy phiếu
            line.purchase_order_line_id = self.env['purchase.order.line'].create(
                self.env['purchase.order.line']._prepare_purchase_order_line(
                    line.product_id, line.quantity, line.product_uom_id or line.product_id.uom_id,
                    line.company_id, vendor, order))

    def _add_replenishment_stock(self):
        self.ensure_one()
        lines = self.product_line_ids.filtered(lambda line: not line.stock_move_id)
        not_storable = lines.filtered(lambda line: not line.product_id.is_storable)
        if not_storable:
            raise UserError(_(
                'These products do not track inventory, so their stock cannot be replenished: %s',
                ', '.join(not_storable.product_id.mapped('display_name'))))
        for line in lines:
            line._add_stock()
        if lines:
            self._message_log(body=Markup('%s<ul>%s</ul>') % (
                _('Stock has been replenished:'),
                Markup().join(Markup('<li>%s: +%s %s (%s)</li>') % (
                    line.product_id.display_name,
                    formatLang(self.env, line.quantity, dp='Product Unit'),
                    line.product_uom_id.name or '',
                    line.stock_move_id.location_dest_id.display_name,
                ) for line in lines)))

    # ------------------------------------------------------------
    # Rút lại / hủy sau khi đã duyệt
    # ------------------------------------------------------------

    def _check_stock_not_replenished(self):
        """Tồn đã cộng có thể đã xuất dùng nên không tự trừ lại; duyệt lại thì tồn sẽ bị cộng đôi."""
        done = self.sudo().filtered('product_line_ids.stock_move_id')
        if done:
            raise UserError(_(
                'The stock of request "%s" has already been replenished. '
                'Adjust the stock with a physical inventory instead.', done[0].name))

    def _release_draft_purchase_orders(self):
        """Phiếu mua hàng rút duyệt: xóa dòng PO nháp như khi hủy phiếu. PO đã gửi/xác nhận thì chặn, nếu không
        duyệt lại sẽ tạo PO thứ hai."""
        for request in self.sudo().filtered(
                lambda r: r.approval_type == 'mrp_stock' and r.product_line_ids.purchase_order_line_id):
            orders = request.product_line_ids.purchase_order_line_id.order_id
            locked = orders.filtered(lambda order: order.state not in ('draft', 'cancel'))
            if locked:
                raise UserError(_(
                    'Purchase order %s is already being processed. Cancel it before changing this request.',
                    ', '.join(locked.mapped('name'))))
            data = request._cancel_approval_request()
            if any(data.values()):
                request._log_po_cancellation_to_chatter(data)

    def action_withdraw(self, approver=None):
        self._check_stock_not_replenished()
        self._release_draft_purchase_orders()
        return super().action_withdraw(approver)

    def action_refuse(self, approver=None):
        self._check_stock_not_replenished()
        self._release_draft_purchase_orders()
        return super().action_refuse(approver)

    def action_draft(self):
        self._check_stock_not_replenished()
        self._release_draft_purchase_orders()
        return super().action_draft()

    def action_cancel(self):
        # PO của phiếu hủy do core xử lý (approvals_purchase)
        self._check_stock_not_replenished()
        return super().action_cancel()

    def action_view_stock_moves(self):
        """Smart button: các dịch chuyển điều chỉnh tồn của phiếu bổ sung hàng."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Stock Adjustments'),
            'res_model': 'stock.move.line',
            'views': [(self.env.ref('stock.view_move_line_tree').id, 'list'), (False, 'form')],
            'domain': [('move_id', 'in', self.product_line_ids.stock_move_id.ids)],
            'context': {'create': False},
        }
