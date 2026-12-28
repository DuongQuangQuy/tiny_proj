from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    intercompany_journal_id = fields.Many2one(
        'account.journal', string='Inter-Company Journal', copy=False,
        help='Journal of the other company used for the counterpart payment. '
             'If empty, the inter-company payment journal set on the other company is used.')

    def _get_intercompany_journal(self, company, currency):
        """Sổ của công ty đối ứng để ghi thanh toán, theo thứ tự: sổ chọn riêng trên sổ này, sổ cấu hình trên công ty
        đối ứng, sổ cùng loại đầu tiên cùng tiền tệ."""
        self.ensure_one()
        if self.intercompany_journal_id.company_id == company:
            return self.intercompany_journal_id
        company_journal = company.intercompany_payment_journal_id
        if company_journal.active and company_journal.company_id == company:
            return company_journal
        return self.search([
            ('company_id', '=', company.id), ('type', '=', self.type),
        ]).filtered(lambda journal: (journal.currency_id or company.currency_id) == currency)[:1]
