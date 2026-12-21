from odoo.tests import tagged
from odoo.addons.to_wallet.tests.test_wallet_cash_journal import TestWalletCashJournal


@tagged('post_install', '-at_install')
class TestWalletLoyalty(TestWalletCashJournal):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reward_wallet_type = cls.env['wallet.type'].create({
            'name': 'Reward (Test)',
            'loyalty_bonus_account_id': cls.company_data['default_account_expense'].id,
            'loyalty_bonus_journal_id': cls.company_data['default_journal_misc'].id,
        })
        cls.rule = cls.env['wallet.loyalty.rule'].create({
            'name': 'Bonus 50%',
            'currency_id': cls.env.company.currency_id.id,
            'wallet_type_id': cls.wallet_type.id,
            'reward_wallet_type_id': cls.reward_wallet_type.id,
            'reward_type': 'percent',
            'reward_value': 50,
            'min_amount': 1,
        })

    def test_loyalty_top_up_cash_journal(self):
        """Nạp qua sổ thiếu tài khoản chờ: ví nạp và ví thưởng đều được cộng."""
        payment = self._create_wallet_top_up(1000, loyalty_rule_id=self.rule.id)
        payment.action_post()
        self.assertEqual(self._wallet(self.wallet_type).amount, 1000)
        self.assertEqual(self._wallet(self.reward_wallet_type).amount, 500)
        self.assertTrue(payment.loyalty_bonus_move_id)

    def test_loyalty_repost_no_duplicate_bonus(self):
        """Xác nhận lại payment không thưởng thêm lần nữa."""
        payment = self._create_wallet_top_up(1000, loyalty_rule_id=self.rule.id)
        payment.action_post()
        payment.state = 'draft'
        payment.action_post()
        self.assertEqual(self._wallet(self.reward_wallet_type).amount, 500)
