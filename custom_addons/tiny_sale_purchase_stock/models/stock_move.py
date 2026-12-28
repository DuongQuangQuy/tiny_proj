from odoo import Command, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _receive_delivered_quantity(self, delivery_move_lines):
        """Ghi số lượng (và lô) bên sản xuất đã giao vào các dịch chuyển nhận đang mở của một dòng PO.
        Giao dư thì dịch chuyển cuối nhận hết phần dư. Trả về các dịch chuyển có nhận hàng."""
        line_vals = {move: [] for move in self}
        remaining = {move: move.product_uom_qty for move in self}
        for delivery_line in delivery_move_lines:
            uom = delivery_line.product_uom_id
            qty = delivery_line.quantity
            for move in self:
                take = qty
                if move != self[-1]:
                    take = min(qty, max(move.product_uom._compute_quantity(remaining[move], uom), 0.0))
                if uom.compare(take, 0.0) <= 0:
                    continue
                vals = move._prepare_move_line_vals(quantity=0)
                vals.update(product_uom_id=uom.id, quantity=take, picked=True)
                vals['lot_id'] = move._get_receipt_lot(delivery_line.lot_id).id
                line_vals[move].append(vals)
                remaining[move] -= uom._compute_quantity(take, move.product_uom)
                qty -= take
        received_moves = self.filtered(lambda move: line_vals[move])
        for move in received_moves:
            move.write({'move_line_ids': [
                *[Command.delete(line.id) for line in move.move_line_ids],
                *[Command.create(vals) for vals in line_vals[move]],
            ]})
            move.move_line_ids._apply_putaway_strategy()
        return received_moves

    def _get_receipt_lot(self, lot):
        """Lô để nhận ở công ty thương mại. Lô dùng chung thì lấy luôn, lô riêng của công ty sản xuất thì tìm hoặc
        tạo lô cùng tên cho công ty thương mại."""
        self.ensure_one()
        if not lot.company_id or lot.company_id == self.company_id:
            return lot
        return lot.search([
            ('name', '=', lot.name), ('product_id', '=', lot.product_id.id), ('company_id', '=', self.company_id.id),
        ], limit=1) or lot.create({
            'name': lot.name, 'product_id': lot.product_id.id, 'company_id': self.company_id.id})

    def _reduce_receipt_demand(self, qty):
        """Giảm nhu cầu các dịch chuyển nhận đang mở đi `qty` (đơn vị của sản phẩm), hết nhu cầu thì hủy."""
        for move in self:
            uom = move.product_id.uom_id
            if uom.compare(qty, 0.0) <= 0:
                break
            cut = min(qty, move.product_qty)
            qty -= cut
            if uom.compare(cut, move.product_qty) >= 0:
                move._action_cancel()
            else:
                move.product_uom_qty -= uom._compute_quantity(cut, move.product_uom)
