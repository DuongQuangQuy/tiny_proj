from odoo import Command, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _get_intercompany_order_line(self):
        """Dòng đơn hàng bên kia: hóa đơn bán của sản xuất -> dòng PO, hóa đơn mua của thương mại -> dòng SO sản xuất.
        Dòng tạm ứng (down payment) và dòng nhập tay không có dòng đơn hàng bên kia."""
        self.ensure_one()
        if self.move_id.is_purchase_document(include_receipts=True):
            if not self.purchase_line_id:
                return self.env['sale.order.line']
            return self.purchase_line_id._get_multi_origin_sale_line()
        purchase_line = self.env['purchase.order.line']
        sale_line = self.sale_line_ids[:1]
        if not sale_line.product_id or sale_line.is_downpayment or sale_line.display_type:
            return purchase_line
        purchase_order = sale_line.order_id._get_multi_origin_purchase_order()
        if not purchase_order:
            return purchase_line
        return purchase_order.order_line & sale_line._get_multi_origin_purchase_line(purchase_order)

    def _prepare_intercompany_line_vals(self, company, is_purchase, order_line):
        self.ensure_one()
        vals = {
            'display_type': self.display_type,
            'sequence': self.sequence,
            'name': self.name,
        }
        if self.display_type != 'product':
            return vals
        product = self.product_id.filtered(lambda p: not p.company_id or p.company_id == company).with_company(company)
        preferred_taxes = product.supplier_taxes_id if is_purchase else product.taxes_id
        if order_line:
            preferred_taxes |= order_line.tax_ids
        taxes = self.tax_ids._get_intercompany_taxes(
            company, 'purchase' if is_purchase else 'sale', preferred_taxes)
        price_unit = self.price_unit
        # Một bên giá đã gồm thuế, một bên chưa: quy đổi đơn giá để thành tiền không đổi
        included = any(self.tax_ids.mapped('price_include'))
        counterpart_included = any(taxes.mapped('price_include'))
        factor = self.quantity * (1 - self.discount / 100)
        if included != counterpart_included and factor:
            price_unit = (self.price_total if counterpart_included else self.price_subtotal) / factor
        vals.update({
            'product_id': product.id,
            'product_uom_id': self.product_uom_id.id,
            'quantity': self.quantity,
            'discount': self.discount,
            'price_unit': price_unit,
            'tax_ids': [Command.set(taxes.ids)],
        })
        if order_line and is_purchase:
            vals['purchase_line_id'] = order_line.id
        elif order_line:
            vals['sale_line_ids'] = [Command.set(order_line.ids)]
        return vals
