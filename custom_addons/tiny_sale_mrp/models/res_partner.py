from odoo import models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def write(self, vals):
        changed = self.browse()
        if 'code' in vals:
            changed = self.filtered(lambda partner: (partner.code or '') != (vals['code'] or ''))
        res = super().write(vals)
        if changed:
            changed._recompute_production_full_name()
        return res

    def _recompute_production_full_name(self):
        """Mã KH nằm trong tên đầy đủ của lệnh sản xuất. Lệnh nối với đơn gốc qua PO bằng số chứng từ nên
        @api.depends không theo được, phải tìm ngược: SO gốc -> PO -> SO công ty sản xuất -> lệnh."""
        orders = self.env['sale.order'].sudo().search([('partner_id', 'child_of', self.ids)])
        if not orders:
            return
        purchases = orders._get_purchase_orders()
        if purchases:
            orders |= orders.search([('purchase_multi_origin', 'in', purchases.mapped('name'))])
        productions = self.env['mrp.production'].sudo().search([
            '|', ('sale_line_id.order_id', 'in', orders.ids), ('reference_ids.sale_ids', 'in', orders.ids)])
        self.env.add_to_compute(productions._fields['full_name'], productions)
