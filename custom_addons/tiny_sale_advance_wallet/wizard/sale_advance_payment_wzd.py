# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountVoucherWizard(models.TransientModel):
    _inherit = 'account.voucher.wizard'

    is_wallet = fields.Boolean(string='Pay by Wallet', default=False)
    journal_id = fields.Many2one(
        comodel_name='account.journal',
        string='Journal',
        required=False,
    )
    wallet_id = fields.Many2one(
        comodel_name='wallet',
        string='Wallet',
        domain="[('partner_id', '=', partner_id), ('company_id', '=', company_id)]",
    )
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        compute='_compute_partner_id',
        store=False,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        compute='_compute_partner_id',
        store=False,
    )
    wallet_type_id = fields.Many2one(
        comodel_name='wallet.type',
        string='Wallet Type',
    )

    @api.depends('order_id')
    def _compute_partner_id(self):
        for wzd in self:
            wzd.partner_id = wzd.order_id.partner_invoice_id.commercial_partner_id
            wzd.company_id = wzd.order_id.company_id

    @api.onchange('is_wallet')
    def _onchange_is_wallet(self):
        if not self.is_wallet:
            self.wallet_id = False
            self.wallet_type_id = False

    @api.onchange('wallet_type_id', 'order_id')
    def _onchange_wallet_type_id(self):
        if self.is_wallet and self.wallet_type_id and self.order_id:
            partner = self.order_id.partner_invoice_id.commercial_partner_id
            wallet = partner._create_wallet_if_not_exist(
                self.wallet_type_id,
                self.order_id.currency_id
            )
            self.wallet_id = wallet

    def _get_advance_type_from_journal(self, journal):
        if journal.type == 'cash':
            return 'cash'
        return 'bank'

    def _check_wallet_balance(self, wallet, amount):
        if not wallet:
            raise UserError(self.env._('Please select a wallet for the deposit!'))
        sale_currency = self.order_id.currency_id
        check_amount = amount
        if wallet.currency_id != sale_currency:
            check_amount = sale_currency._convert(
                amount, wallet.currency_id, self.order_id.company_id,
                self.date or fields.Date.today(),
            )
        if wallet.currency_id.compare_amounts(wallet.amount, check_amount) < 0:
            raise UserError(
                self.env._(
                    'Insufficient wallet balance! (Current balance: %s %s)'
                ) % (wallet.amount, wallet.currency_id.name)
            )

    def _prepare_wallet_advance_vals(self, sale, wallet, amount):
        return {
            'date': self.date,
            'sale_id': sale.id,
            'company_id': sale.company_id.id,
            'currency_id': sale.currency_id.id,
            'advance_type': 'wallet',
            'transaction_type': 'deposit',
            'amount': amount,
        }

    def _prepare_wallet_advance_move_vals(self, sale, wallet):
        partner = sale.partner_invoice_id.commercial_partner_id
        receivable_account = partner.property_account_receivable_id
        if not receivable_account:
            raise UserError(self.env._('The customer has no receivable account configured!'))

        amount = self.amount_advance
        journal_currency = self.journal_currency_id or sale.company_id.currency_id
        company_currency = sale.company_id.currency_id
        date = self.date or fields.Date.today()
        line_name = self.payment_ref or sale.name

        if journal_currency != company_currency:
            amount_company = journal_currency._convert(
                amount, company_currency, sale.company_id, date
            )
        else:
            amount_company = amount

        return {
            'move_type': 'entry',
            'date': date,
            'journal_id': self.journal_id.id,
            'ref': line_name,
            'company_id': sale.company_id.id,
            'line_ids': [
                (0, 0, {
                    'account_id': receivable_account.id,
                    'partner_id': partner.id,
                    'debit': amount_company,
                    'credit': 0.0,
                    'amount_currency': amount,
                    'currency_id': journal_currency.id,
                    'wallet_id': wallet.id,
                    'name': line_name,
                }),
                (0, 0, {
                    'account_id': receivable_account.id,
                    'partner_id': partner.id,
                    'debit': 0.0,
                    'credit': amount_company,
                    'amount_currency': -amount,
                    'currency_id': journal_currency.id,
                    'name': line_name,
                }),
            ],
        }

    def _create_wallet_advance(self, sale):
        self.ensure_one()
        wallet = self.wallet_id
        self._check_wallet_balance(wallet, self.currency_amount)

        move_vals = self._prepare_wallet_advance_move_vals(sale, wallet)
        move = self.env['account.move'].create(move_vals)
        move.action_post()

        dr_line = move.line_ids.filtered(
            lambda l: l.wallet_id
            and l.debit > 0
            and l.account_id.account_type == 'asset_receivable'
        )[:1]
        # Ví chỉ bị trừ khi dòng Nợ 131 được đối soát với các dòng Có 131 gắn ví (tiền nạp vào ví). Nếu số dư ví có
        # phần không có bút toán tương ứng (dữ liệu cũ) thì ví bị trừ thiếu: chặn lại để không ghi nhận cọc sai.
        deducted = abs(dr_line.wallet_amount_currency)
        if dr_line.currency_id.compare_amounts(deducted, abs(dr_line.amount_currency)) != 0:
            raise UserError(self.env._(
                "The wallet could only be charged %(charged)s of %(amount)s because part of its balance has no "
                "matching accounting entry. Please ask your accountant to check wallet %(wallet)s.",
                charged=dr_line.currency_id.format(deducted),
                amount=dr_line.currency_id.format(abs(dr_line.amount_currency)),
                wallet=wallet.display_name,
            ))
        wallet_history = dr_line.matched_credit_ids.wallet_history_id[:1]

        advance_vals = self._prepare_wallet_advance_vals(sale, wallet, self.currency_amount)
        advance_vals['move_id'] = move.id
        if wallet_history:
            advance_vals['wallet_history_id'] = wallet_history.id
        self.env['sale.advance.line'].create(advance_vals)

    def _create_cash_bank_advance(self, sale):
        self.ensure_one()
        payment_obj = self.env['account.payment']
        payment_vals = self._prepare_payment_vals(sale)
        payment = payment_obj.create(payment_vals)
        sale.account_payment_ids |= payment
        payment.action_post()

        advance_type = self._get_advance_type_from_journal(self.journal_id)
        transaction_type = 'refund' if self.payment_type == 'outbound' else 'deposit'
        self.env['sale.advance.line'].create({
            'date': self.date,
            'sale_id': sale.id,
            'company_id': sale.company_id.id,
            'currency_id': self.journal_currency_id.id,
            'advance_type': advance_type,
            'transaction_type': transaction_type,
            'amount': self.currency_amount,
            'payment_id': payment.id,
        })

    def _check_refund_wallet(self, sale, amount):
        advance_lines = sale.advance_line_ids.filtered(lambda l: l.state != 'cancel')
        total_deposit = sum(advance_lines.filtered(lambda l: l.transaction_type == 'deposit').mapped('amount'))
        total_refund = sum(advance_lines.filtered(lambda l: l.transaction_type == 'refund').mapped('amount'))
        remaining = total_deposit - total_refund
        if sale.currency_id.compare_amounts(remaining, 0) <= 0:
            raise UserError(self.env._('There is no remaining deposit to refund!'))
        return remaining

    def _amount_in_sale_currency(self, sale, line, amount_currency, amount):
        """Quy đổi số tiền của một dòng bút toán sang tiền tệ đơn bán."""
        line_currency = line.currency_id or line.company_id.currency_id
        value = amount_currency if line.currency_id else amount
        if line_currency != sale.currency_id:
            value = line_currency._convert(value, sale.currency_id, sale.company_id, line.date or fields.Date.today())
        return value

    def _get_open_advance_lines(self, sale):
        """Các dòng 131 của khoản cọc còn mở (chưa cấn trừ hoá đơn, chưa hoàn).

        :return: (dòng Có cọc còn mở, dòng Nợ hoàn cọc tiền mặt/ngân hàng còn mở)
        """
        receivable = lambda l: (l.account_id.account_type == 'asset_receivable' and l.parent_state == 'posted'
                                and not l.reconciled and not l.wallet_id)
        wallet_deposit_moves = sale.advance_line_ids.filtered(
            lambda l: l.advance_type == 'wallet' and l.transaction_type == 'deposit'
            and l.state != 'cancel' and l.move_id
        ).move_id
        payments = sale.account_payment_ids.filtered(lambda p: p.state not in ('draft', 'cancel', 'rejected'))
        credit_lines = (wallet_deposit_moves.line_ids | payments.filtered(
            lambda p: p.payment_type == 'inbound').move_id.line_ids).filtered(lambda l: receivable(l) and l.credit > 0)
        debit_lines = payments.filtered(
            lambda p: p.payment_type == 'outbound').move_id.line_ids.filtered(lambda l: receivable(l) and l.debit > 0)
        return credit_lines, debit_lines

    def _get_refundable_advance(self, sale):
        """Số cọc còn được hoàn (theo tiền tệ đơn bán): cọc chưa cấn trừ hoá đơn trừ phần đã hoàn tiền mặt/ngân hàng."""
        credit_lines, debit_lines = self._get_open_advance_lines(sale)
        open_credit = sum(-self._amount_in_sale_currency(sale, l, l.amount_residual_currency, l.amount_residual)
                          for l in credit_lines)
        open_debit = sum(self._amount_in_sale_currency(sale, l, l.amount_residual_currency, l.amount_residual)
                         for l in debit_lines)
        return open_credit - open_debit

    def _prepare_wallet_refund_move_vals(self, sale, wallet, amount):
        """Bút toán hoàn cọc về ví (theo tiền tệ đơn bán = tiền tệ ví):

          Nợ 131 (không gắn ví) = amount  <- cấn với các dòng Có cọc còn mở (đóng khoản cọc)
          Có 131 (gắn ví)       = amount  <- tiền vào ví, có bút toán để sau này dùng ví đối soát được

        Trước đây ghi Có vào tài khoản tiền của sổ nhật ký: ví tăng nhưng không có dòng Có 131 gắn ví, nên khi dùng
        số tiền này ví không bị trừ; đồng thời tài khoản tiền bị ghi giảm dù không có tiền ra.
        """
        partner = sale.partner_invoice_id.commercial_partner_id
        receivable_account = partner.property_account_receivable_id
        if not receivable_account:
            raise UserError(self.env._('The customer has no receivable account configured!'))
        currency = sale.currency_id
        company_currency = sale.company_id.currency_id
        date = self.date or fields.Date.today()
        line_name = self.payment_ref or sale.name
        amount_company = currency._convert(amount, company_currency, sale.company_id, date)
        common = {'account_id': receivable_account.id, 'partner_id': partner.id, 'currency_id': currency.id, 'name': line_name}
        return {
            'move_type': 'entry',
            'date': date,
            'journal_id': self.journal_id.id,
            'ref': line_name,
            'company_id': sale.company_id.id,
            'line_ids': [
                (0, 0, {**common, 'debit': amount_company, 'credit': 0.0, 'amount_currency': amount}),
                (0, 0, {**common, 'debit': 0.0, 'credit': amount_company, 'amount_currency': -amount,
                        'wallet_id': wallet.id, 'wallet_amount_currency': -amount}),
            ],
        }

    def _create_wallet_refund(self, sale):
        self.ensure_one()
        wallet = self.wallet_id
        if not wallet:
            raise UserError(self.env._('Please select a wallet to refund the deposit to!'))
        if not self.journal_id:
            raise UserError(self.env._('Please select a payment method (Journal)!'))
        currency = sale.currency_id
        if wallet.currency_id != currency:
            raise UserError(self.env._(
                'The wallet currency (%(wallet)s) must be the same as the sale order currency (%(sale)s)!',
                wallet=wallet.currency_id.name, sale=currency.name))
        wallet.check_before_top_up_wallet(self.currency_amount)

        amount = self.currency_amount
        self._check_refund_wallet(sale, amount)
        # Chỉ hoàn phần cọc chưa cấn trừ vào hoá đơn (cọc đã dùng cho hoá đơn thì không hoàn lại ví được)
        refundable = self._get_refundable_advance(sale)
        if currency.compare_amounts(amount, refundable) > 0:
            raise UserError(self.env._(
                'Only %(refundable)s of the deposit has not been applied to invoices and can be refunded!',
                refundable=currency.format(max(refundable, 0.0))))

        refund_move = self.env['account.move'].create(
            self._prepare_wallet_refund_move_vals(sale, wallet, amount)
        )
        # Dòng Có 131 gắn ví -> to_wallet tạo lịch sử ví loại 'refund' khi vào sổ
        refund_move.with_context(wallet_add_history_type='refund').action_post()

        refund_dr_line = refund_move.line_ids.filtered(lambda l: not l.wallet_id and l.debit > 0)
        credit_lines, _debit_lines = self._get_open_advance_lines(sale)
        (refund_dr_line | credit_lines).reconcile()
        if not refund_dr_line.reconciled:
            raise UserError(self.env._('The deposit could not be fully closed by the refund, please check the deposit entries!'))

        refund_cr_line = refund_move.line_ids.filtered(lambda l: l.wallet_id)
        refund_history = refund_cr_line.wallet_history_ids.filtered(lambda h: h.state == 'done')[:1]
        if not refund_history:
            raise UserError(self.env._('The wallet transaction for the refund could not be created!'))
        self.env['sale.advance.line'].create({
            'date': self.date,
            'sale_id': sale.id,
            'company_id': sale.company_id.id,
            'currency_id': currency.id,
            'advance_type': 'wallet',
            'transaction_type': 'refund',
            'amount': amount,
            'move_id': refund_move.id,
            'wallet_history_id': refund_history.id,
        })

    def make_advance_payment(self):
        self.ensure_one()
        sale_ids = self.env.context.get('active_ids', [])
        if not sale_ids:
            return {'type': 'ir.actions.act_window_close'}
        sale = self.env['sale.order'].browse(sale_ids[0])

        if self.is_wallet:
            if self.payment_type == 'inbound':
                self._create_wallet_advance(sale)
            else:
                self._create_wallet_refund(sale)
        else:
            if not self.journal_id:
                raise UserError(self.env._('Please select a payment method (Journal)!'))
            if self.payment_type == 'outbound':
                advance_lines = sale.advance_line_ids.filtered(lambda l: l.state != 'cancel')
                total_deposit = sum(advance_lines.filtered(lambda l: l.transaction_type == 'deposit').mapped('amount'))
                total_refund = sum(advance_lines.filtered(lambda l: l.transaction_type == 'refund').mapped('amount'))
                if sale.currency_id.compare_amounts(total_deposit - total_refund, 0) <= 0:
                    raise UserError(self.env._('There is no remaining deposit to refund!'))
            self._create_cash_bank_advance(sale)

        return {'type': 'ir.actions.act_window_close'}
