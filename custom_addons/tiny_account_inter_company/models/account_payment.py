from odoo import api, fields, models, _
from odoo.tools import clean_context

VALID_STATES = ('in_process', 'paid')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    intercompany_payment_id = fields.Many2one(
        'account.payment', string='Inter-Company Payment', copy=False, readonly=True, index='btree_not_null')
    intercompany_payment_name = fields.Char(
        string='Inter-Company Payment Number', compute='_compute_intercompany_payment_name', compute_sudo=True)

    @api.depends('intercompany_payment_id.name', 'intercompany_payment_id.company_id.name')
    def _compute_intercompany_payment_name(self):
        for payment in self:
            counterpart = payment.intercompany_payment_id
            payment.intercompany_payment_name = counterpart and '%s - %s' % (
                counterpart.name or _('Draft'), counterpart.company_id.name)

    def action_post(self):
        res = super().action_post()
        skip_ids = self.env.context.get('skip_intercompany_payment_ids', ())
        for payment in self.filtered(lambda p: p.state in VALID_STATES):
            company = payment.company_id._get_intercompany_counterpart(payment.partner_id, 'sync_intercompany_payment')
            if company and payment.id in skip_ids:
                payment.sudo().message_post(body=_(
                    'The counterpart payment was not created in %(company)s: the counterpart invoice is missing or '
                    'is already paid there. Please check it manually.', company=company.name))
            elif company:
                payment.sudo()._sync_intercompany_payment(company)
        return res

    def action_draft(self):
        res = super().action_draft()
        self._notify_intercompany_payment()
        return res

    def action_cancel(self):
        res = super().action_cancel()
        self._notify_intercompany_payment()
        return res

    def _notify_intercompany_payment(self):
        for payment in self.sudo().filtered(lambda p: p.intercompany_payment_id.state in VALID_STATES):
            payment.intercompany_payment_id.message_post(body=_(
                'The counterpart payment %(payment)s of %(company)s has been reset to draft or cancelled. '
                'Please check this payment.', payment=payment.name, company=payment.company_id.name))

    def _sync_intercompany_payment(self, company):
        """Tạo và xác nhận thanh toán đối ứng: bên này chi thì bên kia thu, cùng số tiền và ngày."""
        self.ensure_one()
        counterpart = self.intercompany_payment_id.filtered(lambda p: p.state not in ('canceled', 'rejected'))
        if counterpart.state in VALID_STATES:
            if self.currency_id != counterpart.currency_id \
                    or self.currency_id.compare_amounts(self.amount, counterpart.amount) != 0:
                self.message_post(body=_(
                    'The amount is different from the counterpart payment %(payment)s of %(company)s. Please check it.',
                    payment=counterpart.name, company=company.name))
            return
        target = self.env['account.payment'].with_context(clean_context(self.env.context)).with_company(company)
        vals = {
            'date': self.date,
            'amount': self.amount,
            'currency_id': self.currency_id.id,
            'memo': self.memo,
        }
        if counterpart:
            counterpart = target.browse(counterpart.id)
            counterpart.write(vals)
        else:
            payment_type = 'inbound' if self.payment_type == 'outbound' else 'outbound'
            journal = self.journal_id._get_intercompany_journal(company, self.currency_id)
            method_lines = self.env['account.payment.method.line']
            if journal:
                method_lines = journal._get_available_payment_method_lines(payment_type)
            if not method_lines:
                self.message_post(body=_(
                    'No suitable journal found in %(company)s for the counterpart payment. '
                    'Please set the inter-company payment journal on that company or create the payment manually.',
                    company=company.name))
                return
            counterpart = target.create({
                **vals,
                'payment_type': payment_type,
                'partner_type': 'customer' if self.partner_type == 'supplier' else 'supplier',
                'partner_id': self.company_id.partner_id.id,
                'company_id': company.id,
                'journal_id': journal.id,
                'payment_method_line_id': (
                    method_lines.filtered(lambda line: line.code == 'manual') or method_lines)[:1].id,
            })
        # Liên kết trước khi xác nhận để bên kia không tạo ngược lại
        counterpart.intercompany_payment_id = self
        self.intercompany_payment_id = counterpart
        counterpart.action_post()
        counterpart.message_post(body=_(
            'Confirmed automatically from payment %(payment)s of %(company)s.',
            payment=self.name, company=self.company_id.name))

    def _match_intercompany_payment(self, invoices):
        """Khớp thanh toán đối ứng vào hóa đơn đối ứng của các hóa đơn mà thanh toán này vừa được khớp."""
        for payment in self.sudo():
            counterpart = payment.intercompany_payment_id
            if counterpart.state not in VALID_STATES:
                continue
            company = counterpart.company_id
            moves = invoices.sudo().intercompany_move_id.filtered(
                lambda m: m.state == 'posted' and m.company_id == company)
            if not moves:
                continue
            lines = (counterpart.move_id | moves).line_ids.with_context(
                clean_context(self.env.context)).with_company(company).filtered(
                lambda l: l.parent_state == 'posted' and not l.reconciled
                and l.account_id.account_type in payment._get_valid_payment_account_types())
            for account in lines.filtered(lambda l: l.move_id == counterpart.move_id).account_id:
                lines.filtered(lambda l: l.account_id == account and not l.reconciled).reconcile()
            # Như wizard chuẩn: thanh toán không có bút toán thì hóa đơn chỉ biết qua liên kết này
            for move in moves:
                move.matched_payment_ids += counterpart
