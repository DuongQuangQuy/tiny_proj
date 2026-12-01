import logging

from odoo import SUPERUSER_ID, api
from odoo.tools import float_compare

_logger = logging.getLogger(__name__)

LINE_USD_FIELDS = ['price_unit_usd', 'rrp_intl_usd', 'rrp_showroom_usd', 'wsp_price_usd', 'ecom_price_usd', 'wsp2_price_usd']


def migrate(cr, version):
    """Tính lại các giá USD đã lưu để làm tròn đến hàng đơn vị. Lỗi thì chỉ ghi log, không chặn việc nâng cấp."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    _update_rrp_showroom(env)
    lines = env['sale.estimate.line'].search([])
    estimates = env['sale.estimate'].search([])
    try:
        with cr.savepoint():
            for field in LINE_USD_FIELDS:
                env.add_to_compute(lines._fields[field], lines)
            env.add_to_compute(estimates._fields['amount_total_usd'], estimates)
            lines.flush_recordset(LINE_USD_FIELDS)
            estimates.flush_recordset(['amount_total_usd'])
        _logger.info('tiny_sale_mrp: rounded USD prices of %s estimate lines', len(lines))
    except Exception:
        _logger.exception('tiny_sale_mrp: could not recompute USD prices of estimate lines')


def _update_rrp_showroom(env):
    """RRP showroom đổi mặc định từ Mark up 2 sang Mark up 2 (LV2). Chỉ cập nhật phiếu nháp chưa sửa tay;
    phiếu đã chốt giá/tạo đơn và RRP đã sửa tay giữ nguyên."""
    lines = env['sale.estimate.line'].search([('estimate_id.state', '=', 'draft')])
    try:
        with env.cr.savepoint():
            count = 0
            for line in lines:
                rounding = line.currency_id.rounding if line.currency_id else 0.01
                if float_compare(line.rrp_showroom, line._round_price(line.showroom_markup_2),
                                 precision_rounding=rounding) == 0:
                    line.rrp_showroom = line._round_price(line.showroom_markup_3)
                    count += 1
            env.flush_all()
        _logger.info('tiny_sale_mrp: set RRP showroom to Mark up 2 (LV2) on %s draft estimate lines', count)
    except Exception:
        _logger.exception('tiny_sale_mrp: could not update RRP showroom of draft estimate lines')
