from odoo import models


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    def _post_payments(self, to_process, edit_mode=False):
        """Dữ liệu cũ: hóa đơn chưa có hóa đơn đối ứng, hoặc bên kia đã tự ghi thanh toán rồi thì không tạo thanh toán
        đối ứng để tránh ghi trùng tiền."""
        skip_ids = []
        for vals in to_process:
            payment = vals['payment'].sudo()
            invoices = vals['to_reconcile'].move_id.sudo()
            invoices._link_existing_intercompany_invoice()
            counterparts = invoices.intercompany_move_id.filtered(lambda move: move.state == 'posted')
            to_pay = min(payment.amount, abs(sum(vals['to_reconcile'].mapped('amount_residual_currency'))))
            if len(counterparts) < len(invoices) or payment.currency_id.compare_amounts(
                    counterparts._get_intercompany_amount_to_pay(), to_pay) < 0:
                skip_ids.append(payment.id)
        return super(AccountPaymentRegister, self.with_context(
            skip_intercompany_payment_ids=skip_ids))._post_payments(to_process, edit_mode=edit_mode)

    def _reconcile_payments(self, to_process, edit_mode=False):
        res = super()._reconcile_payments(to_process, edit_mode=edit_mode)
        for vals in to_process:
            vals['payment']._match_intercompany_payment(vals['to_reconcile'].move_id)
        return res
