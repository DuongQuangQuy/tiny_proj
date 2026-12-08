import logging
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_is_zero, formatLang
from odoo.tools.date_utils import float_to_time

# Báo giá WS: chưa có tiền cọc thì in cọc theo tỷ lệ này
WS_DEPOSIT_RATE = 0.5

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    partner_code = fields.Char(string='Customer Code', related='partner_id.code', store=True)
    ship_to = fields.Selection([('shop', 'Store'), ('address_cus', 'Customer Address')], default='shop', string='Ship to')

    @api.model_create_multi
    def create(self, vals_list):
        # Mã đơn YYMMDD-OR-xx (thương mại) / YYMMDD-PO-xx (sản xuất), đánh số theo ngày đặt hàng
        for vals in vals_list:
            if vals.get('name', _("New")) != _("New"):
                continue
            company = self.env['res.company'].browse(vals.get('company_id')) if vals.get('company_id') else self.env.company
            if company.is_service:
                code = 'tiny.sale.order.service'
            elif company.is_mrp:
                code = 'tiny.sale.order.mrp'
            else:
                continue
            date_order = fields.Datetime.to_datetime(vals.get('date_order')) or fields.Datetime.now()
            seq_date = fields.Datetime.context_timestamp(self, date_order)
            name = self.env['ir.sequence'].with_company(company).next_by_code(code, sequence_date=seq_date)
            if name:
                vals['name'] = name
        return super().create(vals_list)

    def action_preview_sale_order(self):
        # Nút "Xem trước" mở mẫu in Tiny Ink dạng HTML thay cho trang portal
        self.ensure_one()
        return self.env.ref('tiny_sale.action_report_saleorder_preview').report_action(self, config=False)

    def action_preview_sale_order_ws(self):
        # Nút "Xem trước WS" mở mẫu Báo giá WS dạng HTML
        self.ensure_one()
        return self.env.ref('tiny_sale.action_report_saleorder_ws_preview').report_action(self, config=False)

    def _ws_format_number(self, value, digits=None):
        """Số trên Báo giá WS theo định dạng ngôn ngữ của khách; số chẵn bỏ phần thập phân (875, 1.750)."""
        self.ensure_one()
        value = value or 0.0
        if digits is None:
            digits = self.currency_id.decimal_places
        if float_is_zero(value - round(value), precision_digits=digits):
            digits = 0
        lang_env = self.with_context(lang=self.partner_id.lang or self.env.lang).env
        return formatLang(lang_env, value, digits=digits)

    def _ws_format_amount(self, amount, symbol=False):
        """Số tiền trên Báo giá WS, symbol=True thì kèm ký hiệu tiền tệ ($2.625)."""
        self.ensure_one()
        currency = self.currency_id
        res = self._ws_format_number(currency.round(amount or 0.0), currency.decimal_places)
        if not symbol:
            return res
        return '%s%s' % (currency.symbol, res) if currency.position == 'before' else '%s %s' % (res, currency.symbol)

    def _ws_get_deposit(self):
        """(tiền cọc, % cọc) trên Báo giá WS: đã có cọc thì lấy số cọc thật, chưa có thì cọc 50% tổng đơn."""
        self.ensure_one()
        # total_advance thuộc sale_advance_payment, không phụ thuộc cứng nên kiểm tra trước
        advance = self.total_advance if 'total_advance' in self._fields else 0.0
        if advance and advance > 0:
            deposit = advance
        else:
            deposit = self.currency_id.round(self.amount_total * WS_DEPOSIT_RATE)
        percent = round(deposit / self.amount_total * 100) if self.amount_total else 0
        return deposit, percent
