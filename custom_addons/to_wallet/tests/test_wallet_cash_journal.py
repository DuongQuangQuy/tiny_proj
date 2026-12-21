from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestWalletCashJournal(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wallet_type = cls.env['wallet.type'].create({'name': 'Consumption (Test)'})
        cls.cash_journal = cls.company_data['default_journal_cash']
        # Sổ tiền mặt không cấu hình tài khoản chờ: Odoo 19 không sinh bút toán cho payment
        cls.cash_journal.inbound_payment_method_line_ids.payment_account_id = False

    @classmethod
    def _create_wallet_top_up(cls, amount, **vals):
        payment = cls.env['account.payment'].create({
            'amount': amount,
            'is_wallet': True,
            'wallet_amount': amount,
            'wallet_type_id': cls.wallet_type.id,
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': cls.partner_a.id,
            'journal_id': cls.cash_journal.id,
            **vals,
        })
        # Bản community tự gán tài khoản chờ lúc tạo; mô phỏng bản enterprise để tái hiện lỗi
        payment.outstanding_account_id = False
        return payment

    def _wallet(self, wallet_type):
        return self.partner_a.commercial_partner_id.wallet_ids.filtered(lambda w: w.wallet_type_id == wallet_type)

    def test_top_up_cash_journal_without_outstanding_account(self):
        """Payment ví luôn có bút toán, nên ví được cộng dù sổ thiếu tài khoản chờ."""
        payment = self._create_wallet_top_up(1000)
        payment.action_post()
        self.assertTrue(payment.move_id)
        self.assertEqual(self._wallet(self.wallet_type).amount, 1000)

    def test_top_up_uses_payment_method_account_configured_later(self):
        """Payment tạo trước khi cấu hình sổ lấy lại tài khoản chờ của phương thức thanh toán."""
        payment = self._create_wallet_top_up(1000)
        cash_account = self.cash_journal.default_account_id
        payment.payment_method_line_id.payment_account_id = cash_account
        payment.outstanding_account_id = False
        payment.action_post()
        self.assertIn(cash_account, payment.move_id.line_ids.account_id)
        self.assertEqual(self._wallet(self.wallet_type).amount, 1000)
