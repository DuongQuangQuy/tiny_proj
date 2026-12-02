import logging
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.date_utils import float_to_time

_logger = logging.getLogger(__name__)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    sale_multi_origin = fields.Char(string='Origin sale company mrp')

    def button_confirm(self):
        res = super().button_confirm()
        for rec in self:
            if rec.company_id.is_service and (bool(rec._get_sale_orders()) or rec._is_purchase_from_mrp_company()):
                manufacturing_so = rec._create_sale_company_mrp()
                if manufacturing_so:
                    rec.sale_multi_origin = manufacturing_so.name
        return res

    def _is_purchase_from_mrp_company(self):
        """PO tạo tay (không từ SO) chỉ đẩy sang cty sản xuất khi nhà cung cấp là chính cty sản xuất"""
        self.ensure_one()
        mrp_company = self.env['res.company'].sudo().search([('is_mrp', '=', True)], limit=1)
        if not mrp_company or not self.partner_id:
            return False
        return self.partner_id.commercial_partner_id == mrp_company.partner_id.commercial_partner_id

    def _create_sale_company_mrp(self):
        """Tạo Sale Order cho công ty sản xuất (is_mrp = True)"""
        self.ensure_one()
        mrp_company = self.env['res.company'].sudo().search([('is_mrp', '=', True)], limit=1)
        if not mrp_company:
            return
        customer = self.company_id.partner_id
        if not customer:
            return
        so_vals = {
            'partner_id': customer.id,
            'company_id': mrp_company.id,
            'currency_id': self.currency_id.id,
            'date_order': fields.Datetime.now(),
            'origin': self.name,
            'purchase_multi_origin': self.name,
            'order_line': [],
        }
        for po_line in self.order_line:
            so_line_vals = po_line.vals_lines_so_multi()
            sale_lines = po_line.sudo().sale_line_id or po_line.move_dest_ids.mapped('sale_line_id')
            if sale_lines:
                sale_line = sale_lines[0]
                so_line_vals.update({
                    'image_128': sale_line.image_128,
                    'product_size': sale_line.product_size,
                    'note': sale_line.note,
                    'code_fabric': sale_line.code_fabric.id,
                    'product_pattern_id': sale_line.product_pattern_id.id,
                    'product_pattern_image': sale_line.product_pattern_image,
                    'note_pattern': sale_line.note_pattern,
                })
            else:
                # PO tạo tay (không có dòng SO gốc): mã họa tiết lấy theo sản phẩm, hình lấy hình sản phẩm
                so_line_vals.update(po_line._vals_pattern_from_product())
            so_vals['order_line'].append((0, 0, so_line_vals))

        manufacturing_so = self.env['sale.order'].with_company(mrp_company).sudo().create(so_vals)
        manufacturing_so.sudo().action_confirm()
        return manufacturing_so

class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"
    
    def vals_lines_so_multi(self):
        vals = {
            'product_id': self.product_id.id,
            'name': self.name,
            'product_uom_qty': self.product_qty,
            'product_uom_id': self.product_uom_id.id,
            'price_unit': self.price_unit,

        }
        return vals

    def _vals_pattern_from_product(self):
        """Hình, mã họa tiết và hình họa tiết của dòng SO sản xuất lấy theo sản phẩm của dòng PO."""
        product = self.sudo().product_id
        image = product.image_128
        return {
            'image_128': image,
            'product_pattern_id': product.id,
            'product_pattern_image': image,
        }