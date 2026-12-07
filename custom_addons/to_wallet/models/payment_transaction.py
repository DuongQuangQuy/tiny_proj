import logging

from werkzeug import urls

from odoo import api, models, fields, _
from odoo.exceptions import ValidationError
from odoo.addons.payment import utils as payment_utils

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    wallet_id = fields.Many2one('wallet', string='Wallet', readonly=True)
    wallet_history_ids = fields.One2many(
        comodel_name='wallet.history', inverse_name='payment_transaction_id',
        string='Wallet Transaction Histories', readonly=True)

    @api.model
    def _compute_reference(self, provider_code, prefix=None, separator='-', **kwargs):
        """ Override of `payment` to ensure that APS' requirements for references are satisfied.

        APS' requirements for transaction are as follows:
        - References can only be made of alphanumeric characters and/or '-' and '_'.
          The prefix is generated with 'tx' as default. This prevents the prefix from being
          generated based on document names that may contain non-allowed characters
          (eg: INV/2020/...).

        :param str provider_code: The code of the provider handling the transaction.
        :param str prefix: The custom prefix used to compute the full reference.
        :param str separator: The custom separator used to separate the prefix from the suffix.
        :return: The unique reference for the transaction.
        :rtype: str
        """
        if provider_code == 'wallet':
            prefix = payment_utils.singularize_reference_prefix(prefix='WALLET/PAYMENT', separator='/')

        return super()._compute_reference(provider_code, prefix=prefix, separator=separator, **kwargs)

    def _prepare_wallet_payment(self):
        self.ensure_one()
        return {
            'is_wallet': True,
            'wallet_type_id': self.wallet_id.wallet_type_id.id,
            'wallet_amount': abs(self.amount),  # A tx may have a negative amount, but a payment must >= 0
        }

    def _create_payment(self, **extra_create_values):
        if self.wallet_id:
            if self.sudo().provider_id.code == 'wallet':
                return self.env['account.payment']
            if extra_create_values is None:
                extra_create_values = {}
            extra_create_values.update(self._prepare_wallet_payment())
        return super(PaymentTransaction, self)._create_payment(**extra_create_values)

    def _create_wallet_payment_history(self, amount=None, force_done=True, **extra_value):
        self.ensure_one()
        if not self.wallet_id:
            raise ValidationError(_("No wallet linked to the specified payment transaction was found!"))
        return self.wallet_id._create_wallet_history(
            amount=amount or -self.amount,
            history_type='payment',
            force_done=force_done,
            payment_transaction_id=self.id,
            **extra_value
        )

    def _check_wallet_balance(self):
        """Lý do ví không đủ số dư để thanh toán giao dịch này, hoặc False.

        Trừ đi phần đã ghi nhận vào lịch sử ví của chính giao dịch (khi xử lý lại).
        """
        self.ensure_one()
        wallet = self.wallet_id
        wallet_histories = self.wallet_history_ids.filtered(lambda h: h.state != 'cancel')
        remaining = self.amount - abs(sum(wallet_histories.mapped('amount')))
        if self.currency_id.compare_amounts(remaining, wallet.amount) > 0:
            return _("Wallet balance is unavailable! (Remaining balance: %s)") % (wallet.currency_id.format(wallet.amount))
        if self.currency_id.compare_amounts(remaining, 0) > 0:
            try:
                wallet._check_accounting_balance(remaining)
            except ValidationError as e:
                return str(e)
        return False

    def _wallet_post_process(self):
        """Ghi nhận thanh toán bằng ví cho các giao dịch ví đã thành công.

        Odoo 19 thay `_reconcile_after_done` bằng `_post_process`; logic nghiệp vụ giữ nguyên như bản cũ:
        - Không có hóa đơn: tạo lịch sử thanh toán (trừ ví), khi hóa đơn được vào sổ sau đó `account.move._post`
          sẽ gắn lịch sử này vào dòng phải thu và đối soát.
        - Có hóa đơn: mỗi hóa đơn tạo một lịch sử thanh toán theo số còn phải thu, vào sổ hóa đơn và đối soát với ví.
        """
        context = {
            'force_pay_by_wallet': True,
            'skip_creating_wallet_history': self.env.context.get('skip_creating_wallet_history', {})
        }
        for tx in self:
            error = tx._check_wallet_balance()
            if error:
                # Số dư đã đổi giữa lúc xác nhận và lúc hậu xử lý: không trừ ví, để lại dấu vết cho kế toán xử lý
                _logger.warning("E-Wallet: cannot post-process transaction %s: %s", tx.reference, error)
                tx.state_message = error
                continue
            invoices = tx.invoice_ids
            if not invoices:
                if not tx.wallet_history_ids.filtered(lambda h: h.state != 'cancel'):
                    tx._create_wallet_payment_history()
                continue
            for invoice in invoices:
                # On the invoice there is only one line with account type 'asset_receivable'
                receivable_line = invoice.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
                if receivable_line.wallet_history_ids.filtered(
                        lambda h: h.state != 'cancel' and h.payment_transaction_id == tx):
                    continue  # Đã xử lý
                amount = -1 * receivable_line.amount_residual_currency
                wallet_history = tx._create_wallet_payment_history(amount=amount, account_move_line_ids=[(4, receivable_line.id)])
                context['skip_creating_wallet_history'][receivable_line.id] = wallet_history.ids
                # Validate invoices and reconcile invoices with wallet once the transaction is confirmed
                invoice.filtered(lambda inv: inv.state == 'draft').with_context(**context).action_post()
                # Make sure the data in the cache is identical to the data edited after calling `action_post()`
                receivable_line.invalidate_recordset(['reconciled'])
                if not receivable_line.reconciled:
                    tx.wallet_id.with_context(**context)._reconcile_wallet(receivable_line)

    def _post_process(self):
        """Override of `payment` (Odoo 19) to record wallet payments of confirmed wallet transactions."""
        wallet_txs = self.filtered(
            lambda t: t.state == 'done' and t.wallet_id and t.sudo().provider_id.code == 'wallet'
            and t.operation != 'validation'
        )
        wallet_txs._wallet_post_process()
        return super()._post_process()

    def _extract_amount_data(self, payment_data):
        """Override of `payment`: the wallet provider does not send amount data, the wallet balance is checked instead."""
        if self.provider_code != 'wallet':
            return super()._extract_amount_data(payment_data)
        return None

    def _apply_updates(self, payment_data):
        """Override of `payment` (Odoo 19, replaces `_process_notification_data`) to confirm a wallet payment.

        Note: self.ensure_one() from `_process`
        """
        if self.provider_code != 'wallet':
            return super()._apply_updates(payment_data)

        update_vals = {}
        if not self.wallet_id:
            wallet_id = payment_data.get('wallet_id', False)
            if not wallet_id:
                raise ValidationError(_('E-Wallet: Unable to identify transaction wallet!'))
            wallet = self.env['wallet'].browse(int(wallet_id)).exists()
            # Chỉ được dùng ví của chính khách hàng trên giao dịch, đúng tiền tệ và cho phép thanh toán online
            if not wallet or wallet.partner_id.commercial_partner_id != self.partner_id.commercial_partner_id \
                    or wallet.currency_id != self.currency_id or not wallet.wallet_type_id.allow_pay_online:
                raise ValidationError(_('E-Wallet: Unable to identify transaction wallet!'))
            update_vals['wallet_id'] = wallet.id
        update_vals['provider_reference'] = payment_utils.singularize_reference_prefix(prefix='WALLET/PAYMENT', separator='/')
        self.write(update_vals)
        error = self._check_wallet_balance()
        if error:
            self._set_error(error)
            return
        self._set_done()

    @api.model
    def genarate_payment_link_top_up_or_withdraw_wallet(self, wallet_id, amount, wallet_operation='top-up'):
        wallet_id = int(wallet_id)
        amount = float(amount)
        if wallet_id:
            wallet_sudo = self.env['wallet'].sudo().browse(wallet_id).exists()
        base_url = self.get_base_url()  # Don't generate links for the wrong website
        currency = wallet_sudo.currency_id
        reference_prefix = f'WALLET/{wallet_operation.upper()}'
        url_params = {
            'reference': payment_utils.singularize_reference_prefix(prefix=reference_prefix, separator='/'),
            'amount': amount,
            'access_token': payment_utils.generate_access_token(wallet_sudo.partner_id.id, amount, currency.id, env=self.env),
            'wallet_id': wallet_id,
        }
        if wallet_operation == 'top-up':
            return f'{base_url}/payment/pay?{urls.url_encode(url_params)}'
        if wallet_operation == 'withdraw':
            return f'{base_url}/my/wallets/withdraw?{urls.url_encode(url_params)}'
        return f'{base_url}/my/wallets'

    def _set_pending(self, state_message=None, extra_allowed_states=()):
        txs_to_process = super(PaymentTransaction, self)._set_pending(
            state_message=state_message, extra_allowed_states=extra_allowed_states)
        for tx in (txs_to_process if txs_to_process is not None else self):
            wallet = tx.wallet_id
            # Create pending wallet history to schedule verification to backend users
            if wallet and tx.provider_id.code != 'wallet' \
                    and not tx.wallet_history_ids.filtered(lambda h: h.state != 'cancel'):
                wallet._create_wallet_history(
                    amount=tx.amount,
                    history_type='top-up',
                    payment_transaction_id=tx.id,
                )
        return txs_to_process
