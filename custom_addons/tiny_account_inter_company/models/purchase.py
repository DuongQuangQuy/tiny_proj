from odoo import api, fields, models

from .account_payment import VALID_STATES


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    is_intercompany_order = fields.Boolean(
        string='Inter-Company Order', compute='_compute_is_intercompany_order')
    # Nhân viên mua hàng không có quyền đọc thanh toán: chỉ kế toán thấy danh sách, người khác thấy số tổng
    intercompany_payment_ids = fields.Many2many(
        'account.payment', string='Deposits and Bill Payments', compute='_compute_intercompany_payments', compute_sudo=True,
        groups='account.group_account_invoice,account.group_account_readonly')
    intercompany_amount_advance = fields.Monetary(
        string='Deposits Not Yet Applied', compute='_compute_intercompany_payments', compute_sudo=True,
        help='Deposits of the sales order of the manufacturing company which are not matched with a bill yet.')
    intercompany_amount_billed = fields.Monetary(
        string='Total Billed', compute='_compute_intercompany_payments', compute_sudo=True,
        help='Total of the confirmed bills of this order, credit notes deducted.')
    intercompany_amount_paid = fields.Monetary(
        string='Paid on Bills', compute='_compute_intercompany_payments', compute_sudo=True,
        help='Amount paid on these bills, including the payments waiting for the bank reconciliation.')
    intercompany_amount_due = fields.Monetary(
        string='Remaining on Bills', compute='_compute_intercompany_payments', compute_sudo=True)

    @api.depends('company_id.is_service', 'partner_id.commercial_partner_id')
    def _compute_is_intercompany_order(self):
        for order in self:
            order.is_intercompany_order = order.company_id.is_service and order._is_purchase_from_mrp_company()

    @api.depends(
        'currency_id', 'invoice_ids.state', 'invoice_ids.amount_total', 'invoice_ids.amount_residual',
        'invoice_ids.reconciled_payment_ids.state', 'invoice_ids.reconciled_payment_ids.amount')
    def _compute_intercompany_payments(self):
        for order in self:
            moves = order.invoice_ids._origin
            # Đặt cọc trên SO sản xuất không gắn với PO, tìm qua thanh toán đối ứng
            advances = order._get_multi_origin_sale_order().account_payment_ids.intercompany_payment_id.filtered(
                lambda p: p.company_id == order.company_id)
            payments = moves.reconciled_payment_ids | advances
            posted = moves.filtered(lambda m: m.state == 'posted')
            billed = due = 0.0
            for move in posted:
                sign = -1 if move.move_type == 'in_refund' else 1
                billed += sign * order._convert_intercompany_amount(move.amount_total, move)
                due += sign * order._convert_intercompany_amount(move.amount_residual, move)
            pending = sum(
                order._get_intercompany_pending_amount(payment, posted)
                for payment in payments if not payment.move_id and payment.state in VALID_STATES)
            due -= min(pending, max(due, 0.0))
            order.intercompany_payment_ids = payments.sorted(lambda p: (p.date, p.id), reverse=True)
            order.intercompany_amount_advance = sum(
                order._get_intercompany_unapplied_amount(payment) for payment in advances)
            order.intercompany_amount_billed = billed
            order.intercompany_amount_paid = billed - due
            order.intercompany_amount_due = due

    def _get_multi_origin_sale_order(self):
        """SO công ty sản xuất được tạo từ PO này."""
        self.ensure_one()
        sale_order = self.env['sale.order']
        if not self.sale_multi_origin:
            return sale_order
        return sale_order.search([
            ('name', '=', self.sale_multi_origin),
            ('purchase_multi_origin', '=', self.name),
            ('company_id.is_mrp', '=', True),
        ], limit=1)

    def _convert_intercompany_amount(self, amount, record):
        """Quy đổi số tiền của hóa đơn/thanh toán sang tiền tệ của PO theo ngày chứng từ."""
        self.ensure_one()
        return record.currency_id._convert(amount, self.currency_id, self.company_id, record.date)

    def _get_intercompany_unapplied_amount(self, payment):
        """Phần tiền cọc chưa khớp vào hóa đơn; hoàn cọc thì ra số âm."""
        self.ensure_one()
        if payment.state not in VALID_STATES:
            return 0.0
        if payment.move_id:
            amount = sum(payment.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type in payment._get_valid_payment_account_types()
            ).mapped('amount_residual_currency'))
        elif payment.invoice_ids:
            # Đã gắn vào hóa đơn, tính ở _get_intercompany_pending_amount
            amount = 0.0
        else:
            amount = payment.amount if payment.payment_type == 'outbound' else -payment.amount
        return self._convert_intercompany_amount(amount, payment)

    def _get_intercompany_pending_amount(self, payment, moves):
        """Thanh toán chưa có bút toán (chờ đối soát sao kê) nên chưa trừ vào số còn nợ của hóa đơn. Một thanh toán trả
        cho hóa đơn của nhiều PO thì chia theo số còn nợ của từng hóa đơn."""
        self.ensure_one()
        invoices = payment.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type != 'in_refund')
        total = sum(invoices.mapped('amount_residual'))
        if payment.payment_type != 'outbound' or not total:
            return 0.0
        amount = payment.amount * sum((invoices & moves).mapped('amount_residual')) / total
        return self._convert_intercompany_amount(amount, payment)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    def _get_multi_origin_sale_line(self):
        """Dòng SO công ty sản xuất được tạo từ dòng PO này."""
        self.ensure_one()
        order = self.order_id
        return order._get_multi_origin_sale_order().order_line.filtered(
            lambda line: not line.display_type and not line.is_downpayment
            and line._get_multi_origin_purchase_line(order) == self)[:1]
