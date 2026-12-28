import logging
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.date_utils import float_to_time

_logger = logging.getLogger(__name__)


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def vals_lines_so_multi(self):
        res = super().vals_lines_so_multi()
        route = self.env['stock.route'].search([('is_mrp', '=', True)], limit=1)
        res.update({
            'route_ids': route.ids,
            'purchase_line_multi_origin_id': self.id,
        })
        return res

    def _get_open_receipt_moves(self, product):
        """Dịch chuyển nhận hàng từ nhà cung cấp chưa xong của dòng PO (không tính phiếu trả hàng)."""
        return self.move_ids.filtered(
            lambda move: move.state not in ('done', 'cancel') and move.product_id == product
            and move.picking_code in ('incoming', 'dropship') and move.picking_id
            and not move.origin_returned_move_id).sorted('id')

    def _find_candidate(self, product_id, product_qty, product_uom, location_id, name, origin, company_id, values):
        """Công ty thương mại: chỉ cộng số lượng vào dòng PO của chính dòng SO đó, không cộng vào dòng cùng sản phẩm."""
        lines = self
        if company_id.is_service and values.get('sale_line_id'):
            lines = self.filtered(
                lambda line: values['sale_line_id'] in (line.sale_line_id | line.move_dest_ids.sale_line_id).ids)
        return super(PurchaseOrderLine, lines)._find_candidate(
            product_id, product_qty, product_uom, location_id, name, origin, company_id, values)
