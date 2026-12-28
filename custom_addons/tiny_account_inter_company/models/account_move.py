from collections import defaultdict

from odoo import Command, api, fields, models, _
from odoo.tools import clean_context

# Biên lai mua của thương mại cũng ra hóa đơn bán bên sản xuất, để SO tính đúng số lượng đã xuất hóa đơn
COUNTERPART_TYPES = {
    'out_invoice': 'in_invoice',
    'out_refund': 'in_refund',
    'out_receipt': 'in_receipt',
    'in_invoice': 'out_invoice',
    'in_refund': 'out_refund',
    'in_receipt': 'out_invoice',
}


class AccountMove(models.Model):
    _inherit = 'account.move'

    intercompany_move_id = fields.Many2one(
        'account.move', string='Inter-Company Invoice', copy=False, readonly=True, index='btree_not_null')
    # Người dùng chỉ thuộc một công ty không đọc được hóa đơn bên kia nên chỉ hiện số hóa đơn
    intercompany_move_name = fields.Char(
        string='Inter-Company Invoice Number', compute='_compute_intercompany_move_name', compute_sudo=True)

    @api.depends('intercompany_move_id.name', 'intercompany_move_id.company_id.name')
    def _compute_intercompany_move_name(self):
        for move in self:
            counterpart = move.intercompany_move_id
            move.intercompany_move_name = counterpart and '%s - %s' % (
                counterpart.name or _('Draft'), counterpart.company_id.name)

    def _post(self, soft=True):
        posted = super()._post(soft)
        for move in posted.filtered(lambda m: m.move_type in COUNTERPART_TYPES):
            company = move.company_id._get_intercompany_counterpart(move.partner_id, 'sync_intercompany_invoice')
            if company:
                move.sudo()._sync_intercompany_invoice(company)
        return posted

    def button_draft(self):
        res = super().button_draft()
        for move in self.sudo().filtered(lambda m: m.intercompany_move_id.state == 'posted'):
            move.intercompany_move_id.message_post(body=_(
                'The counterpart invoice %(invoice)s of %(company)s has been reset to draft or cancelled. '
                'Please check this invoice.', invoice=move.name, company=move.company_id.name))
        return res

    def js_assign_outstanding_line(self, line_id):
        res = super().js_assign_outstanding_line(line_id)
        self.env['account.move.line'].browse(line_id).payment_id._match_intercompany_payment(self)
        return res

    def _sync_intercompany_invoice(self, company):
        """Tạo (hoặc lấy hóa đơn có sẵn) và xác nhận hóa đơn đối ứng ở công ty kia."""
        self.ensure_one()
        order_lines = {
            line: line._get_intercompany_order_line()
            for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        }
        counterpart = self.intercompany_move_id.filtered(lambda m: m.state != 'cancel') \
            or self._find_intercompany_invoice(company, order_lines)
        if counterpart.state != 'posted':
            target = self.env['account.move'].with_context(clean_context(self.env.context)).with_company(company)
            vals = self._prepare_intercompany_invoice_vals(company, order_lines)
            if counterpart:
                counterpart = target.browse(counterpart.id)
                # Loại chứng từ, công ty giữ theo hóa đơn nháp có sẵn
                vals.pop('move_type')
                vals.pop('company_id')
                vals['invoice_line_ids'].insert(0, Command.clear())
                counterpart.write(vals)
            else:
                counterpart = target.create(vals)
        # Liên kết trước khi xác nhận để bên kia không tạo ngược lại
        self.intercompany_move_id = counterpart
        counterpart.intercompany_move_id = self

        service_company = company if company.is_service else self.company_id
        same_total = self.currency_id == counterpart.currency_id \
            and self.currency_id.compare_amounts(self.amount_total, counterpart.amount_total) == 0
        if not same_total:
            body = _(
                'The totals of the inter-company invoices are different: %(invoice)s (%(company)s) %(total)s, '
                '%(counterpart)s (%(counterpart_company)s) %(counterpart_total)s. '
                'Please check the taxes and confirm the draft invoice manually.',
                invoice=self.name, company=self.company_id.name,
                total=self.currency_id.format(self.amount_total),
                counterpart=counterpart.display_name, counterpart_company=company.name,
                counterpart_total=counterpart.currency_id.format(counterpart.amount_total))
            self.message_post(body=body)
            counterpart.message_post(body=body)
        elif counterpart.state == 'draft' and self._is_intercompany_over_invoiced(order_lines):
            body = _(
                'The invoice %(counterpart)s of %(counterpart_company)s is kept in draft: its order already has other '
                'invoices for the same lines. Please check it is not a duplicate before confirming it.',
                counterpart=counterpart.display_name, counterpart_company=company.name)
            self.message_post(body=body)
            counterpart.message_post(body=body)
        elif counterpart.state == 'draft' and service_company.sync_intercompany_invoice_state == 'posted':
            counterpart.action_post()
            counterpart.message_post(body=_(
                'Confirmed automatically from invoice %(invoice)s of %(company)s.',
                invoice=self.name, company=self.company_id.name))
            # Kế toán thương mại nhập hóa đơn trước thì lấy số hóa đơn bán của bên sản xuất làm số tham chiếu
            if self.is_purchase_document(include_receipts=True) and not self.ref:
                self.ref = counterpart.name

    def _is_intercompany_over_invoiced(self, order_lines):
        """Đơn bên kia đã xuất hóa đơn nhiều hơn bên này: bên kia có hóa đơn nhập tay từ trước (dữ liệu cũ, tách số lượng
        khác), xác nhận thêm sẽ trùng."""
        self.ensure_one()
        if self.move_type in ('out_refund', 'in_refund'):
            return False
        return any(
            order_line.product_uom_id.compare(
                order_line.qty_invoiced, (line.purchase_line_id or line.sale_line_ids[:1]).qty_invoiced) > 0
            for line, order_line in order_lines.items() if order_line)

    def _link_existing_intercompany_invoice(self):
        """Hóa đơn đã xác nhận trước khi bật đồng bộ: nối với hóa đơn đã xác nhận bên kia nếu cùng dòng đơn hàng,
        cùng số lượng và cùng tổng tiền. Chỉ nối, không tạo và không sửa chứng từ."""
        for move in self.sudo().filtered(
                lambda m: m.state == 'posted' and not m.intercompany_move_id and m.move_type in COUNTERPART_TYPES):
            company = move.company_id._get_intercompany_counterpart(move.partner_id, 'sync_intercompany_payment')
            if not company:
                continue
            counterpart = move._find_intercompany_invoice(company, {
                line: line._get_intercompany_order_line()
                for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')})
            if counterpart.state == 'posted' and counterpart.currency_id == move.currency_id \
                    and move.currency_id.compare_amounts(move.amount_total, counterpart.amount_total) == 0:
                move.intercompany_move_id = counterpart
                counterpart.intercompany_move_id = move

    def _get_intercompany_amount_to_pay(self):
        """Số còn phải thanh toán, trừ cả các thanh toán chưa có bút toán (chờ đối soát sao kê)."""
        return sum(
            move.amount_residual - sum(move.matched_payment_ids.filtered(
                lambda p: not p.move_id and p.state in ('in_process', 'paid')).mapped('amount'))
            for move in self)

    def _find_intercompany_invoice(self, company, order_lines):
        """Hóa đơn bên kia đã tạo sẵn (nháp hoặc đã xác nhận) cho đúng các dòng đơn hàng với đúng số lượng này,
        dùng lại để không ra hai hóa đơn cho cùng một lần giao."""
        quantities = defaultdict(float)
        for line, order_line in order_lines.items():
            if order_line:
                quantities[order_line] += line.product_uom_id._compute_quantity(line.quantity, order_line.product_uom_id)
        if not quantities:
            return self.browse()
        from_sale = self.is_sale_document(include_receipts=True)
        refund = self.move_type in ('out_refund', 'in_refund')
        lines = self.env['account.move.line']
        for order_line in quantities:
            lines |= order_line.invoice_lines
        candidates = lines.move_id.filtered(
            lambda m: m.company_id == company and m.state != 'cancel' and not m.intercompany_move_id
            and m.commercial_partner_id == self.company_id.partner_id.commercial_partner_id
            and (m.move_type in ('out_refund', 'in_refund')) == refund)
        for move in candidates.sorted(lambda m: (m.state != 'posted', m.id)):
            move_quantities = defaultdict(float)
            for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product' and l.quantity):
                order_line = line.purchase_line_id if from_sale else line.sale_line_ids[:1]
                if order_line:
                    move_quantities[order_line] += line.product_uom_id._compute_quantity(
                        line.quantity, order_line.product_uom_id)
            if move_quantities.keys() == quantities.keys() and all(
                    order_line.product_uom_id.compare(qty, move_quantities[order_line]) == 0
                    for order_line, qty in quantities.items()):
                return move
        return self.browse()

    def _prepare_intercompany_invoice_vals(self, company, order_lines):
        self.ensure_one()
        move_type = COUNTERPART_TYPES[self.move_type]
        is_purchase = move_type in self.get_purchase_types(include_receipts=True)
        order_names = dict.fromkeys(line.order_id.name for line in order_lines.values() if line)
        payment_term = self.invoice_payment_term_id.filtered(lambda term: not term.company_id)
        vals = {
            'move_type': move_type,
            'company_id': company.id,
            'partner_id': self.company_id.partner_id.id,
            'currency_id': self.currency_id.id,
            'invoice_date': self.invoice_date,
            'invoice_payment_term_id': payment_term.id,
            'invoice_date_due': self.invoice_date_due,
            'invoice_origin': ', '.join(order_names) or self.name,
            'ref': self.name,
            'invoice_line_ids': [
                Command.create(line._prepare_intercompany_line_vals(company, is_purchase, order_lines.get(line)))
                for line in self.invoice_line_ids.sorted(lambda l: (l.sequence, l.id))
            ],
        }
        if is_purchase:
            vals['payment_reference'] = self.payment_reference
        # Hoàn tiền: gắn với hóa đơn gốc bên kia để tự cấn trừ như bên này
        reversed_entry = self.reversed_entry_id.intercompany_move_id
        if reversed_entry.company_id == company:
            vals['reversed_entry_id'] = reversed_entry.id
        return vals
