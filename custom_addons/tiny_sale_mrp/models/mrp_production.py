from odoo import api, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    @api.depends('sale_line_id.order_id', 'reference_ids.sale_ids')
    def _compute_full_name(self):
        super()._compute_full_name()

    @api.depends('sale_line_id.order_id.commitment_date', 'reference_ids.sale_ids.commitment_date')
    def _compute_date_deadline(self):
        """Hạn chót lấy theo ngày giao hàng của SO công ty sản xuất, sửa ngày giao trên SO thì lệnh cập nhật theo.
        SO chưa có ngày giao thì giữ cách tính chuẩn (theo dịch chuyển thành phẩm)."""
        others = self.browse()
        for production in self:
            sale_order = production.sudo()._get_mrp_sale_order()
            if production.state in ('done', 'cancel') or not sale_order.commitment_date:
                others |= production
                continue
            production.date_deadline = sale_order.commitment_date
        if others:
            super(MrpProduction, others)._compute_date_deadline()

    def _get_mrp_sale_order(self):
        """SO trực tiếp của lệnh (ở công ty sản xuất)."""
        self.ensure_one()
        return self.sale_line_id.order_id or self.reference_ids.sale_ids[:1]

    def _get_mrp_sale_line(self):
        """Dòng SO công ty sản xuất của lệnh (số đo, mã vải, họa tiết). Lệnh không gắn dòng thì tìm theo sản phẩm."""
        self.ensure_one()
        if self.sale_line_id:
            return self.sale_line_id
        return self._get_mrp_sale_order().order_line.filtered(
            lambda line: line.product_id == self.product_id)[:1]

    def _prepare_full_name(self):
        """Số lệnh/số đơn công ty thương mại + tên khách (mã KH),
        ví dụ TNM/MO/000063/261112-OR-02 Cult Mia (M-26-0012)."""
        name = super()._prepare_full_name()
        sale_order = self._get_service_sale_order()
        if not sale_order:
            return name
        customer = ' '.join(filter(None, self._get_customer_name_parts(sale_order)))
        return ('%s/%s %s' % (name, sale_order.name, customer)).strip()

    def _get_customer_name_parts(self, sale_order):
        """Tên khách và mã KH dạng "(mã)" của đơn gốc. Người liên hệ chưa có mã thì lấy mã của công ty mẹ."""
        partner = sale_order.partner_id
        code = (partner.code or partner.commercial_partner_id.code or '').strip()
        return (partner.name or '').strip(), code and '(%s)' % code

    def _get_service_sale_order(self):
        """Đơn gốc ở công ty thương mại: SO công ty sản xuất -> PO (purchase_multi_origin) -> SO gốc.
        Không có PO thì lấy luôn SO của lệnh (bán trực tiếp ở công ty sản xuất)."""
        self.ensure_one()
        mrp_sale_order = self.sudo()._get_mrp_sale_order()
        if not mrp_sale_order or not mrp_sale_order.purchase_multi_origin:
            return mrp_sale_order
        purchase_order = self.env['purchase.order'].sudo().search(
            [('name', '=', mrp_sale_order.purchase_multi_origin)], limit=1)
        return purchase_order._get_sale_orders()[:1] or mrp_sale_order
