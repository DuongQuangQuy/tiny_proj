# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import UserError


class SaleAdvanceLine(models.Model):
    _name = 'sale.advance.line'
    _description = 'Sale Advance Line'
    _order = 'date desc, id desc'

    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    sale_id = fields.Many2one(
        comodel_name='sale.order',
        string='Sale Order',
        required=True,
        ondelete='cascade',
        index=True,
    )
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Customer',
        related='sale_id.partner_invoice_id',
        store=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Currency',
        required=True,
    )
    advance_type = fields.Selection(
        selection=[
            ('cash', 'Cash'),
            ('bank', 'Bank'),
            ('wallet', 'Wallet'),
        ],
        string='Payment Method',
        required=True,
        default='bank',
    )
    transaction_type = fields.Selection(
        selection=[
            ('deposit', 'Deposit'),
            ('refund', 'Refund'),
        ],
        string='Transaction Type',
        required=True,
        default='deposit',
    )
    amount = fields.Monetary(
        string='Amount',
        currency_field='currency_id',
    )
    state = fields.Selection(
        selection=[
            ('posted', 'Posted'),
            ('cancel', 'Cancelled'),
        ],
        string='State',
        compute='_compute_state',
        store=True,
    )
    payment_id = fields.Many2one(
        comodel_name='account.payment',
        string='Payment',
        ondelete='set null',
        copy=False,
    )
    wallet_history_id = fields.Many2one(
        comodel_name='wallet.history',
        string='Wallet History',
        ondelete='set null',
        copy=False,
    )
    move_id = fields.Many2one(
        comodel_name='account.move',
        string='Journal Entry',
        ondelete='set null',
        copy=False,
    )

    @api.depends(
        'payment_id.state',
        'wallet_history_id.state',
        'move_id.state',
    )
    def _compute_state(self):
        for rec in self:
            if rec.advance_type == 'wallet':
                move = rec.move_id
                if move and move.state == 'cancel':
                    rec.state = 'cancel'
                else:
                    rec.state = 'posted'
            else:
                payment = rec.payment_id
                # account.payment (v19) dùng trạng thái 'canceled'
                if payment and payment.state == 'canceled':
                    rec.state = 'cancel'
                else:
                    rec.state = 'posted'

    def action_open_document(self):
        self.ensure_one()
        record = self.payment_id or self.move_id
        if not record:
            raise UserError(self.env._('This deposit line has no linked payment or journal entry!'))
        return {
            'type': 'ir.actions.act_window',
            'res_model': record._name,
            'res_id': record.id,
            'views': [(False, 'form')],
            'target': 'current',
        }

    def action_cancel_advance(self):
        """Huỷ khoản cọc tạo sai: huỷ payment tiền mặt/ngân hàng, SO tự tính lại tiền cọc.

        Không tự bỏ đối soát: nếu payment đã cấn trừ hoá đơn, đối soát sao kê hoặc hoàn cọc thì bắt kế toán
        bỏ đối soát trước, tránh hoá đơn/sổ ngân hàng bị mở lại ngầm.
        """
        for line in self:
            if line.state == 'cancel':
                continue
            if line.advance_type == 'wallet':
                # to_wallet không cho đưa bút toán ví về nháp; cọc ví sai thì dùng Hoàn cọc về ví
                raise UserError(self.env._(
                    'Wallet deposits/refunds cannot be cancelled. To reverse a wrong wallet deposit, '
                    'use "Pay sale advanced" with a refund to the wallet.'))
            payment = line.payment_id
            if not payment:
                raise UserError(self.env._('This deposit line has no linked payment!'))
            reconciled = payment.move_id.line_ids.filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids)
            if reconciled:
                raise UserError(self.env._(
                    'Payment %(payment)s is already reconciled (invoice, bank statement or refund). '
                    'Please unreconcile it before cancelling the deposit.',
                    payment=payment.display_name))
            # Như nút Huỷ của core: bút toán đã vào sổ được chuyển sang Huỷ (giữ số chứng từ). Không gọi
            # action_draft trước, vì action_cancel xoá hẳn bút toán đang ở nháp.
            payment.action_cancel()
            line.sale_id.message_post(body=self.env._(
                'Deposit %(payment)s (%(amount)s) has been cancelled.',
                payment=payment.display_name,
                amount=line.currency_id.format(line.amount)))
        return True

    def action_delete_advance(self):
        self.unlink()
        return True

    @api.ondelete(at_uninstall=False)
    def _unlink_except_not_cancelled(self):
        if any(line.state != 'cancel' for line in self):
            raise UserError(self.env._('Only cancelled deposit lines can be deleted!'))
