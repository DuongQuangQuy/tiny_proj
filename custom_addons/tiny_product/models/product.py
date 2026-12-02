import logging
import random
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.barcode import get_barcode_check_digit
from odoo.tools.date_utils import float_to_time

_logger = logging.getLogger(__name__)


class ProductTemplate(models.Model):
    _inherit = "product.template"

    # Mã vải = sản phẩm NVL thuộc danh mục được đánh dấu "NVL vải chính" (trước đây là ô chữ)
    code_fabric = fields.Many2one(
        'product.product', string='Mã vải', domain="[('categ_id.is_main_fabric', '=', True)]")
    note = fields.Text(string='Ghi chú')
    # Khai báo trên template: product.product kế thừa qua _inherits (product_tmpl_id)
    # nên đọc/ghi ở variant sẽ đồng bộ với template và ngược lại.
    fabric_name_standard = fields.Char(string='Tên vải theo chuẩn kho')
    fabric_name_vendor = fields.Char(string='Tên vải theo cách gọi của NCC')
    is_zipper = fields.Boolean(string='Là NVL dây kéo', default=False)
    # Matching Zipper Color: nhiều mã vải có thể dùng chung một mã dây kéo
    matching_zipper_tmpl_id = fields.Many2one('product.template', string='Dây kéo cùng màu')
    # Vải lót: chỉ chọn sản phẩm thuộc danh mục được đánh dấu NVL vải lót
    lining_tmpl_ids = fields.Many2many(
        'product.template', 'product_template_lining_rel', 'product_tmpl_id', 'lining_tmpl_id',
        string='Vải lót', domain="[('categ_id.is_lining', '=', True)]")

    def write(self, vals):
        if 'code_fabric' not in vals:
            return super().write(vals)
        # Đổi mã vải trên template: chỉ cập nhật biến thể đang theo template (trống hoặc bằng mã cũ),
        # biến thể đã sửa riêng thì giữ nguyên
        old_fabric = {tmpl.id: tmpl.code_fabric.id for tmpl in self}
        res = super().write(vals)
        for tmpl in self:
            variants = tmpl.with_context(active_test=False).product_variant_ids.filtered(
                lambda v: not v.code_fabric or v.code_fabric.id == old_fabric[tmpl.id])
            if variants:
                variants.write({'code_fabric': tmpl.code_fabric.id})
        return res

    def action_generate_barcode(self):
        """Sinh barcode cho mọi biến thể (kể cả đã lưu trữ) của các mẫu sản phẩm đang chọn."""
        variants = self.with_context(active_test=False).product_variant_ids
        return variants.action_generate_barcode()


class ProductProduct(models.Model):
    _inherit = "product.product"

    # Mã vải riêng của biến thể: mặc định lấy theo template khi tạo, sửa riêng được
    code_fabric = fields.Many2one(
        'product.product', string='Mã vải', domain="[('categ_id.is_main_fabric', '=', True)]",
        compute='_compute_code_fabric', store=True, readonly=False, precompute=True)
    note = fields.Text(string='Ghi chú')

    @api.model_create_multi
    def create(self, vals_list):
        # Sản phẩm tạo mới chưa có barcode thì tự sinh (kể cả sản phẩm do phiếu dự toán tạo).
        # Context skip_auto_barcode=True để tắt.
        if not self.env.context.get('skip_auto_barcode'):
            missing = [vals for vals in vals_list if not vals.get('barcode')]
            for vals, barcode in zip(missing, self._generate_unique_barcodes(len(missing))):
                vals['barcode'] = barcode
        return super().create(vals_list)

    @api.model
    def _generate_unique_barcodes(self, count):
        """Trả về `count` barcode 13 số ngẫu nhiên, không trùng nhau và không trùng barcode
        sản phẩm/đóng gói đã có. 12 số đầu ngẫu nhiên (số đầu khác 0 để không mất khi mở bằng Excel),
        số cuối là số kiểm tra EAN-13 nên máy quét đọc được như mã EAN-13."""
        if count <= 0:
            return []
        rng = random.SystemRandom()
        Product = self.sudo().with_context(active_test=False)
        Packaging = self.env['product.uom'].sudo()
        result = []
        while len(result) < count:
            need = count - len(result)
            candidates = set()
            while len(candidates) < need:
                body = str(rng.randint(1, 9)) + ''.join(str(rng.randint(0, 9)) for _i in range(11))
                code = body + '0'
                candidates.add(body + str(get_barcode_check_digit(code)))
            candidates -= set(result)
            used = set(Product.search([('barcode', 'in', list(candidates))]).mapped('barcode'))
            used |= set(Packaging.search([('barcode', 'in', list(candidates))]).mapped('barcode'))
            result.extend(candidates - used)
        return result[:count]

    def action_generate_barcode(self):
        """Sinh barcode cho các sản phẩm đang chọn chưa có barcode (sản phẩm đã có thì giữ nguyên)."""
        products = self.filtered(lambda p: not p.barcode)
        for product, barcode in zip(products, self._generate_unique_barcodes(len(products))):
            product.barcode = barcode
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success' if products else 'info',
                'message': _('Generated barcodes for %(count)s product(s).', count=len(products))
                if products else _('All selected products already have a barcode.'),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'} if products else False,
            },
        }

    @api.depends('product_tmpl_id')
    def _compute_code_fabric(self):
        # Chỉ điền khi biến thể chưa có mã; đổi mã trên template được xử lý trong ProductTemplate.write
        for variant in self:
            if not variant.code_fabric:
                variant.code_fabric = variant.product_tmpl_id.code_fabric

    def action_open_item_label(self):
        """Mở popup in tem item cho các sản phẩm đang chọn."""
        return {
            'type': 'ir.actions.act_window',
            'name': _('Print Item Labels'),
            'res_model': 'tiny.product.item.label',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_product_ids': self.ids},
        }


class ProductCategory(models.Model):
    _inherit = "product.category"

    is_lining = fields.Boolean(string='NVL vải lót', default=False)
    is_main_fabric = fields.Boolean(string='Main Fabric Material', default=False)

