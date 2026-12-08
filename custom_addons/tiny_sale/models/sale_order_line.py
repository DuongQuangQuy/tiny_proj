import logging
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.date_utils import float_to_time

_logger = logging.getLogger(__name__)


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    product_size = fields.Char(string='Measurements')
    note = fields.Text(string='Notes')
    default_code = fields.Char(string='Reference Code')
    product_pattern_id = fields.Many2one('product.product', string='Pattern Code')
    # Ảnh lấy bằng compute thay vì onchange: app điện thoại mở dòng đơn bằng kanban/form không có ô ảnh,
    # Odoo bỏ giá trị onchange của ô không có trong view nên ảnh không được lưu
    image_128 = fields.Binary(compute='_compute_image_128', store=True, readonly=False)
    product_pattern_image = fields.Binary(
        string='Pattern Image', compute='_compute_product_pattern_image', store=True, readonly=False)
    note_pattern = fields.Text(string='Pattern Notes')
    code_fabric = fields.Many2one(
        'product.product', string='Fabric Code', domain="[('categ_id.is_main_fabric', '=', True)]",
        compute='_compute_code_fabric', store=True, readonly=False, precompute=True)

    @api.depends('product_id')
    def _compute_image_128(self):
        for line in self:
            line.image_128 = line.product_id.image_128 or False

    @api.depends('product_pattern_id')
    def _compute_product_pattern_image(self):
        for line in self:
            line.product_pattern_image = line.product_pattern_id.image_128 or False

    @api.depends('product_id')
    def _compute_code_fabric(self):
        # code_fabric khai báo riêng trên cả product.product và product.template:
        # ưu tiên biến thể, nếu trống thì lấy từ template (nơi người dùng nhập trên form sản phẩm)
        for rec in self:
            product = rec.product_id
            rec.code_fabric = (product.code_fabric or product.product_tmpl_id.code_fabric) if product else False


    def _ws_get_size(self):
        """Cột SIZE trên Báo giá WS: thuộc tính biến thể (SIZE 8), không có thì lấy số đo."""
        self.ensure_one()
        values = self.product_id.product_template_attribute_value_ids
        if values:
            return ', '.join('%s %s' % (value.attribute_id.name, value.name) for value in values).upper()
        return self.product_size or ''
