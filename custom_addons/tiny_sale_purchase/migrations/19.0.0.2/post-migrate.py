import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """SO công ty sản xuất đã tạo từ PO tạo tay (không có SO gốc): điền hình, mã họa tiết và hình họa tiết
    theo sản phẩm. Chỉ điền ô đang trống. Lỗi thì chỉ ghi log, không chặn nâng cấp."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    try:
        with cr.savepoint():
            orders = env['sale.order'].search([
                ('company_id.is_mrp', '=', True),
                ('purchase_multi_origin', '!=', False),
            ])
            count = 0
            for order in orders:
                purchase = env['purchase.order'].search([
                    ('name', '=', order.purchase_multi_origin),
                    ('company_id.is_service', '=', True),
                ], limit=1)
                # PO đi từ SO thương mại thì dòng SO sản xuất đã chép từ SO gốc, giữ nguyên
                if not purchase or purchase._get_sale_orders():
                    continue
                for line in order.order_line.filtered(lambda l: l.product_id and not l.display_type):
                    image = line.product_id.image_128
                    vals = {}
                    if not line.image_128 and image:
                        vals['image_128'] = image
                    if not line.product_pattern_id:
                        vals['product_pattern_id'] = line.product_id.id
                    if not line.product_pattern_image and image:
                        vals['product_pattern_image'] = image
                    if vals:
                        line.write(vals)
                        count += 1
            _logger.info('tiny_sale_purchase: filled pattern/image on %s manufacturing sale order lines', count)
    except Exception:
        _logger.exception('tiny_sale_purchase: could not fill pattern/image on manufacturing sale order lines')
