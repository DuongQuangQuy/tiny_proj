from collections import defaultdict

from odoo import models, _
from odoo.tools import clean_context


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _action_done(self):
        """Công ty sản xuất giao hàng: tự xác nhận phiếu nhận của PO công ty thương mại theo đúng số lượng giao."""
        # Lấy nhu cầu trước khi xác nhận: xác nhận xong phần thiếu đã tách sang phiếu giao bù hoặc bị hủy
        demands = {}
        for picking in self:
            purchase_order = picking._get_multi_origin_purchase_order()
            if purchase_order:
                demands[picking] = (purchase_order, {
                    move: move.product_qty
                    for move in picking.sudo().move_ids if move.state not in ('done', 'cancel')
                })
        res = super()._action_done()
        for picking, (purchase_order, move_demands) in demands.items():
            picking._sync_multi_origin_receipts(purchase_order, move_demands)
        return res

    def _get_multi_origin_purchase_order(self):
        """PO công ty thương mại của phiếu giao, rỗng nếu phiếu không thuộc luồng hoặc công ty chưa bật đồng bộ."""
        self.ensure_one()
        purchase_order = self.env['purchase.order'].sudo()
        if self.picking_type_code != 'outgoing' or not self.company_id.sudo().is_mrp:
            return purchase_order
        sale_order = self.sudo().move_ids.sale_line_id.order_id[:1]
        if not sale_order.purchase_multi_origin:
            return purchase_order
        # So cả hai chiều: SO nhân bản hoặc SO cũ của PO đã xác nhận lại vẫn giữ purchase_multi_origin
        return purchase_order.search([
            ('name', '=', sale_order.purchase_multi_origin),
            ('sale_multi_origin', '=', sale_order.name),
            ('company_id.is_service', '=', True),
            ('company_id.sync_delivery_receipt', '=', True),
        ], limit=1)

    def _sync_multi_origin_receipts(self, purchase_order, move_demands):
        """Nhận hàng ở công ty thương mại theo phiếu giao vừa xác nhận.

        :param move_demands: {dịch chuyển của phiếu giao: nhu cầu trước khi xác nhận, theo đơn vị của sản phẩm}
        """
        self.ensure_one()
        delivery = self.sudo()
        company = purchase_order.company_id
        purchase_order = purchase_order.with_context(clean_context(self.env.context)).with_company(company)
        closed = self.env.context.get('cancel_backorder')

        delivered_moves = defaultdict(self.env['stock.move'].sudo().browse)  # dòng PO -> dịch chuyển đã giao
        shortages = defaultdict(float)  # dòng PO -> số lượng không giao nữa (đóng phiếu, không tạo phiếu giao bù)
        unmatched_moves = self.env['stock.move'].sudo()
        # Hàng giao lại sau khi trả (có origin_returned_move_id) không thuộc lần nhận đang chờ
        for move in delivery.move_ids.filtered(lambda m: not m.origin_returned_move_id):
            purchase_line = purchase_order.order_line.browse()
            if move.sale_line_id:
                purchase_line = purchase_order.order_line & move.sale_line_id._get_multi_origin_purchase_line(purchase_order)
            done_qty = 0.0
            if move.state == 'done':
                done_qty = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id)
                if purchase_line:
                    delivered_moves[purchase_line] |= move
                else:
                    unmatched_moves |= move
            if closed and purchase_line:
                shortages[purchase_line, move.product_id] += max(move_demands.get(move, 0.0) - done_qty, 0.0)

        received_moves = self.env['stock.move'].sudo()
        for purchase_line, moves in delivered_moves.items():
            for product, product_moves in moves.grouped('product_id').items():
                receipt_moves = purchase_line._get_open_receipt_moves(product)
                if receipt_moves:
                    received_moves |= receipt_moves._receive_delivered_quantity(product_moves.move_line_ids)
                else:
                    unmatched_moves |= product_moves

        for receipt in received_moves.picking_id:
            receipt._validate_multi_origin_receipt(received_moves, shortages)
            receipt.message_post(body=_(
                'Validated automatically from delivery %(delivery)s of %(company)s.',
                delivery=delivery.name, company=delivery.company_id.name))

        # Phần đã đóng mà còn nằm trên phiếu nhận khác hoặc phiếu nhận bù (đơn có nhiều phiếu giao đang mở)
        for (purchase_line, product), shortage in shortages.items():
            purchase_line._get_open_receipt_moves(product)._reduce_receipt_demand(shortage)

        if unmatched_moves:
            delivery.message_post(body=_(
                'No open receipt found on %(purchase)s (%(company)s) for: %(products)s. Please check the receipt manually.',
                purchase=purchase_order.name, company=company.name,
                products=', '.join(unmatched_moves.product_id.mapped('display_name'))))

    def _validate_multi_origin_receipt(self, received_moves, shortages):
        """Xác nhận phiếu nhận. Phần còn lại đúng bằng phần bên giao đã đóng thì đóng luôn, ngược lại tạo phiếu nhận bù.
        Phần đã đóng được trừ khỏi `shortages`."""
        self.ensure_one()
        open_moves = self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        # Dòng bên giao chưa giao thì không nhận, kể cả khi phiếu nhận đã điền sẵn số lượng
        (open_moves - received_moves).picked = False
        remaining = defaultdict(float)
        for move in open_moves:
            received = move.quantity if move in received_moves else 0.0
            qty = move.product_qty - move.product_uom._compute_quantity(received, move.product_id.uom_id)
            remaining[move.purchase_line_id, move.product_id] += max(qty, 0.0)
        close = all(
            product.uom_id.compare(qty, shortages.get((purchase_line, product), 0.0)) <= 0
            for (purchase_line, product), qty in remaining.items())
        if close:
            for key, qty in remaining.items():
                if key in shortages:
                    shortages[key] -= qty
        self.with_context(cancel_backorder=close)._action_done()
