import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Dòng SO tạo từ app điện thoại trước đây không lưu được ảnh (chỉ có onchange): điền ảnh sản phẩm và
    ảnh họa tiết cho ô đang trống. Ô đã có ảnh giữ nguyên. Lỗi thì chỉ ghi log, không chặn nâng cấp."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    try:
        with cr.savepoint():
            lines = env['sale.order.line'].with_context(active_test=False).search([
                ('display_type', '=', False),
                '|',
                '&', ('product_id', '!=', False), ('image_128', '=', False),
                '&', ('product_pattern_id', '!=', False), ('product_pattern_image', '=', False),
            ])
            count = 0
            for line in lines:
                vals = {}
                if not line.image_128 and line.product_id.image_128:
                    vals['image_128'] = line.product_id.image_128
                if not line.product_pattern_image and line.product_pattern_id.image_128:
                    vals['product_pattern_image'] = line.product_pattern_id.image_128
                if vals:
                    line.write(vals)
                    count += 1
            _logger.info('tiny_sale: filled product/pattern image on %s sale order lines', count)
    except Exception:
        _logger.exception('tiny_sale: could not fill product/pattern image on sale order lines')
