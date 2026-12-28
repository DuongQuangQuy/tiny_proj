from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestInterCompanyAccount(TransactionCase):
    """Hóa đơn và thanh toán giữa công ty sản xuất và công ty thương mại."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.service_company, cls.mrp_company = env['res.company'].create([
            {'name': 'Tiny Thuong Mai', 'is_service': True,
             'sync_intercompany_invoice': True, 'sync_intercompany_payment': True},
            {'name': 'Tiny San Xuat', 'is_mrp': True},
        ])
        env['res.company'].search([('is_mrp', '=', True), ('id', '!=', cls.mrp_company.id)]).is_mrp = False
        cls.taxes = {}
        for company in (cls.service_company, cls.mrp_company):
            env['account.chart.template'].try_loading('generic_coa', company, install_demo=False)
            group = env['account.tax.group'].create({'name': 'VAT', 'company_id': company.id})
            for use in ('sale', 'purchase'):
                for amount in (8, 10):
                    cls.taxes[company, use, amount] = env['account.tax'].with_company(company).create({
                        'name': 'VAT %s%%' % amount, 'amount': amount, 'type_tax_use': use,
                        'company_id': company.id, 'tax_group_id': group.id})
        # Như dữ liệu thật: SO sản xuất 10%, PO thương mại 8%
        cls.product, cls.product_b = env['product.product'].create([{
            'name': name, 'type': 'consu', 'company_id': False,
            'taxes_id': [Command.set(cls.taxes[cls.mrp_company, 'sale', 10].ids)],
            'supplier_taxes_id': [Command.set(cls.taxes[cls.service_company, 'purchase', 8].ids)],
        } for name in ('Dam', 'Vay')])
        groups = 'account.group_account_invoice'
        cls.mrp_user = new_test_user(
            env, login='ic_mrp', groups=groups, company_id=cls.mrp_company.id,
            company_ids=[Command.set(cls.mrp_company.ids)])
        cls.service_user = new_test_user(
            env, login='ic_service', groups=groups, company_id=cls.service_company.id,
            company_ids=[Command.set(cls.service_company.ids)])

    def _as(self, record, user):
        return record.with_user(user).with_context(allowed_company_ids=user.company_ids.ids)

    def _create_orders(self, *lines):
        purchase = self.env['purchase.order'].with_company(self.service_company).create({
            'partner_id': self.mrp_company.partner_id.id,
            'company_id': self.service_company.id,
            'order_line': [Command.create({
                'product_id': product.id, 'product_qty': qty, 'price_unit': 100}) for product, qty in lines],
        })
        purchase.button_confirm()
        sale = self.env['sale.order'].search([('purchase_multi_origin', '=', purchase.name)])
        return purchase.with_company(self.service_company), sale.with_company(self.mrp_company)

    def _customer_invoice(self, sale, quantities=None):
        """Hóa đơn bán nháp của công ty sản xuất."""
        invoice = self.env['account.move'].with_company(self.mrp_company).create({
            'move_type': 'out_invoice',
            'partner_id': sale.partner_id.id,
            'invoice_line_ids': [
                Command.create(dict(line._prepare_invoice_line(), quantity=qty))
                for line, qty in zip(sale.order_line, quantities or sale.order_line.mapped('product_uom_qty'))],
        })
        return invoice

    def _vendor_bill(self, purchase, **vals):
        """Hóa đơn mua nháp của công ty thương mại."""
        return self.env['account.move'].with_company(self.service_company).create({
            'move_type': 'in_invoice',
            'partner_id': purchase.partner_id.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [
                Command.create(dict(line._prepare_account_move_line(), quantity=line.product_qty))
                for line in purchase.order_line],
            **vals,
        })

    def _pay(self, invoice, user, **vals):
        return self.env['account.payment'].browse(
            self._as(self.env['account.payment.register'], user).with_context(
                active_model='account.move', active_ids=invoice.ids, allowed_company_ids=user.company_ids.ids,
            ).create(vals)._create_payments().ids)

    def _check_pair(self, invoice, counterpart):
        self.assertEqual(len(counterpart), 1)
        self.assertEqual(counterpart.intercompany_move_id, invoice)
        self.assertEqual(counterpart.state, 'posted')
        self.assertEqual(counterpart.amount_total, invoice.amount_total)
        self.assertEqual(counterpart.amount_tax, invoice.amount_tax)
        self.assertEqual(counterpart.invoice_date, invoice.invoice_date)

    def test_01_customer_invoice_creates_bill(self):
        purchase, sale = self._create_orders((self.product, 5), (self.product_b, 2))
        invoice = self._customer_invoice(sale)
        self.assertEqual(invoice.amount_total, 770)
        self._as(invoice, self.mrp_user).action_post()
        bill = invoice.intercompany_move_id
        self._check_pair(invoice, bill)
        self.assertEqual(bill.move_type, 'in_invoice')
        self.assertEqual(bill.company_id, self.service_company)
        self.assertEqual(bill.ref, invoice.name)
        self.assertEqual(bill.invoice_origin, purchase.name)
        # Theo thuế 10% của hóa đơn, không theo 8% trên PO
        self.assertEqual(bill.invoice_line_ids.tax_ids, self.taxes[self.service_company, 'purchase', 10])
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, purchase.order_line)
        self.assertEqual(purchase.order_line.mapped('qty_invoiced'), [5, 2])
        self.assertEqual(bill.line_ids.account_id.company_ids, self.service_company)
        # Không sinh thêm hóa đơn vòng lại
        self.assertEqual(self.env['account.move'].search_count([('company_id', '=', self.mrp_company.id)]), 1)

    def test_02_bill_creates_customer_invoice(self):
        purchase, sale = self._create_orders((self.product, 5), (self.product, 3))
        bill = self._vendor_bill(purchase)
        self._as(bill, self.service_user).action_post()
        invoice = bill.intercompany_move_id
        self._check_pair(bill, invoice)
        self.assertEqual(invoice.move_type, 'out_invoice')
        self.assertEqual(invoice.company_id, self.mrp_company)
        self.assertEqual(sale.order_line.mapped('qty_invoiced'), [5, 3])
        self.assertEqual(bill.ref, invoice.name)

    def test_03_partial_invoices(self):
        purchase, sale = self._create_orders((self.product, 5))
        for qty in (2, 3):
            invoice = self._customer_invoice(sale, [qty])
            invoice.action_post()
            self._check_pair(invoice, invoice.intercompany_move_id)
        self.assertEqual(purchase.order_line.qty_invoiced, 5)
        self.assertEqual(len(purchase.invoice_ids), 2)

    def test_04_existing_draft_is_reused(self):
        purchase, sale = self._create_orders((self.product, 5))
        bill = self._vendor_bill(purchase)
        self.assertEqual(bill.amount_total, 540)
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        self.assertEqual(invoice.intercompany_move_id, bill)
        self._check_pair(invoice, bill)
        self.assertEqual(purchase.invoice_ids, bill)

    def test_05_existing_posted_is_linked(self):
        purchase, sale = self._create_orders((self.product, 5))
        self.service_company.sync_intercompany_invoice = False
        bill = self._vendor_bill(purchase)
        bill.action_post()
        self.assertFalse(bill.intercompany_move_id)
        self.service_company.sync_intercompany_invoice = True
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        self.assertEqual(invoice.intercompany_move_id, bill)
        self.assertEqual(purchase.invoice_ids, bill)
        # 540 và 550: không sửa hóa đơn đã xác nhận, chỉ cảnh báo
        self.assertEqual(bill.amount_total, 540)
        self.assertIn(bill.name, ''.join(invoice.message_ids.mapped('body')))

    def test_06_missing_tax_keeps_draft(self):
        self.taxes[self.service_company, 'purchase', 10].active = False
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        self.assertEqual(invoice.state, 'posted')
        self.assertEqual(invoice.intercompany_move_id.state, 'draft')

    def test_07_repost_updates_draft(self):
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        invoice.button_draft()
        self.assertEqual(bill.state, 'posted')
        self.assertIn(invoice.name, ''.join(bill.message_ids.mapped('body')))
        bill.button_draft()
        invoice.invoice_line_ids.price_unit = 120
        invoice.action_post()
        self.assertEqual(invoice.intercompany_move_id, bill)
        self._check_pair(invoice, bill)
        self.assertEqual(bill.amount_untaxed, 600)

    def test_08_credit_note(self):
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        refund = invoice._reverse_moves([{'invoice_date': fields.Date.today()}], cancel=True)
        self._check_pair(refund, refund.intercompany_move_id)
        self.assertEqual(refund.intercompany_move_id.move_type, 'in_refund')
        self.assertEqual(invoice.payment_state, 'reversed')
        self.assertEqual(invoice.intercompany_move_id.payment_state, 'reversed')

    def test_09_disabled_or_other_partner(self):
        _purchase, sale = self._create_orders((self.product, 5))
        self.service_company.sync_intercompany_invoice = False
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        self.assertFalse(invoice.intercompany_move_id)
        self.service_company.sync_intercompany_invoice = True
        other = self._customer_invoice(sale)
        other.partner_id = self.env['res.partner'].create({'name': 'Khach khac'})
        other.action_post()
        self.assertFalse(other.intercompany_move_id)

    def test_10_manual_invoice_and_price_included_tax(self):
        """Hóa đơn không từ đơn hàng; bên mua chỉ có thuế đã gồm trong giá."""
        self.taxes[self.service_company, 'purchase', 10].price_include_override = 'tax_included'
        invoice = self.env['account.move'].with_company(self.mrp_company).create({
            'move_type': 'out_invoice', 'partner_id': self.service_company.partner_id.id,
            'invoice_line_ids': [
                Command.create({'display_type': 'line_section', 'name': 'Phi'}),
                Command.create({'name': 'Phi gia cong', 'quantity': 2, 'price_unit': 100, 'discount': 10,
                                'tax_ids': [Command.set(self.taxes[self.mrp_company, 'sale', 10].ids)]})],
        })
        invoice.action_post()
        self._check_pair(invoice, invoice.intercompany_move_id)
        self.assertEqual(len(invoice.intercompany_move_id.invoice_line_ids), 2)

    def test_11_payment_from_service_company(self):
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        payment = self._pay(bill, self.service_user, amount=200)
        counterpart = payment.intercompany_payment_id
        self.assertEqual(
            (counterpart.company_id, counterpart.payment_type, counterpart.partner_type, counterpart.amount),
            (self.mrp_company, 'inbound', 'customer', 200))
        self.assertEqual(counterpart.partner_id, self.service_company.partner_id)
        self.assertEqual(counterpart.journal_id.type, payment.journal_id.type)
        self.assertEqual((bill.amount_residual, invoice.amount_residual), (350, 350))
        self.assertEqual((bill.payment_state, invoice.payment_state), ('partial', 'partial'))
        self._pay(bill, self.service_user)
        self.assertEqual((bill.amount_residual, invoice.amount_residual), (0, 0))
        self.assertEqual(bill.payment_state, invoice.payment_state)
        self.assertEqual(self.env['account.payment'].search_count([
            ('company_id', 'in', (self.service_company | self.mrp_company).ids)]), 4)

    def test_12_payment_from_mrp_company_cash(self):
        _purchase, sale = self._create_orders((self.product, 5))
        invoices = self._customer_invoice(sale, [2]) | self._customer_invoice(sale, [3])
        for invoice in invoices:
            invoice.action_post()
        cash, _service_cash = [self.env['account.journal'].with_company(company).create({
            'name': 'Cash', 'code': 'CSH9', 'type': 'cash', 'company_id': company.id,
        }) for company in (self.mrp_company, self.service_company)]
        payment = self._pay(invoices, self.mrp_user, journal_id=cash.id, group_payment=True)
        self.assertEqual(len(payment), 1)
        self.assertEqual(payment.intercompany_payment_id.payment_type, 'outbound')
        self.assertEqual(payment.intercompany_payment_id.journal_id.type, 'cash')
        self.assertEqual(invoices.intercompany_move_id.mapped('amount_residual'), [0, 0])

    def test_13_advance_payment_then_matched(self):
        """Trả trước rồi mới khớp vào hóa đơn bằng nút Thêm trên hóa đơn; sổ đối ứng theo cấu hình."""
        _purchase, sale = self._create_orders((self.product, 5))
        bank = self.env['account.journal'].search([
            ('company_id', '=', self.service_company.id), ('type', '=', 'bank')], limit=1)
        other_bank = self.env['account.journal'].with_company(self.mrp_company).create({
            'name': 'Bank 2', 'code': 'BNK9', 'type': 'bank', 'company_id': self.mrp_company.id})
        bank.intercompany_journal_id = other_bank
        payment = self.env['account.payment'].with_company(self.service_company).create({
            'payment_type': 'outbound', 'partner_type': 'supplier', 'amount': 550,
            'partner_id': self.mrp_company.partner_id.id, 'journal_id': bank.id})
        payment.action_post()
        self.assertEqual(payment.intercompany_payment_id.journal_id, other_bank)
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        line = payment.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'liability_payable')
        self._as(bill, self.service_user).js_assign_outstanding_line(line.id)
        self.assertEqual((bill.amount_residual, invoice.amount_residual), (0, 0))

    def test_14_payment_disabled_and_cancel(self):
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        self.service_company.sync_intercompany_payment = False
        self.assertFalse(self._pay(bill, self.service_user, amount=100).intercompany_payment_id)
        self.service_company.sync_intercompany_payment = True
        payment = self._pay(bill, self.service_user, amount=100)
        counterpart = payment.intercompany_payment_id
        payment.action_draft()
        self.assertNotIn(counterpart.state, ('draft', 'canceled'))
        self.assertIn(payment.company_id.name, ''.join(counterpart.message_ids.mapped('body')))

    def test_16_old_invoices_payment(self):
        """Hóa đơn xác nhận trước khi bật đồng bộ."""
        self.service_company.sync_intercompany_invoice = False
        purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        # Bên thương mại chưa có hóa đơn: không tạo thanh toán đối ứng
        self.assertFalse(self._pay(invoice, self.mrp_user, amount=50).intercompany_payment_id)
        # Có hóa đơn khớp: tự nối, thanh toán đồng bộ, hóa đơn giữ nguyên
        bill = self._vendor_bill(purchase)
        bill.invoice_line_ids.tax_ids = self.taxes[self.service_company, 'purchase', 10]
        bill.action_post()
        name, lines = bill.name, bill.line_ids
        payment = self._pay(invoice, self.mrp_user, amount=100)
        self.assertEqual(invoice.intercompany_move_id, bill)
        self.assertEqual((bill.name, bill.line_ids, bill.state), (name, lines, 'posted'))
        self.assertEqual(payment.intercompany_payment_id.amount, 100)
        self.assertEqual(bill.amount_residual, 450)

    def test_17_counterpart_already_paid(self):
        """Bên kia đã tự ghi thanh toán: không ghi trùng."""
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        self.service_company.sync_intercompany_payment = False
        self._pay(bill, self.service_user)
        self.service_company.sync_intercompany_payment = True
        payment = self._pay(invoice, self.mrp_user)
        self.assertFalse(payment.intercompany_payment_id)
        self.assertEqual(len(bill.matched_payment_ids), 1)

    def test_18_old_bill_with_other_quantities(self):
        """Thương mại đã nhập hóa đơn cho cả đơn từ trước, sản xuất xuất hóa đơn từng phần: để nháp, không ghi trùng."""
        self.service_company.sync_intercompany_invoice = False
        purchase, sale = self._create_orders((self.product, 5))
        self._vendor_bill(purchase).action_post()
        self.service_company.sync_intercompany_invoice = True
        invoice = self._customer_invoice(sale, [2])
        invoice.action_post()
        self.assertEqual(invoice.intercompany_move_id.state, 'draft')

    def test_19_draft_option(self):
        self.service_company.sync_intercompany_invoice_state = 'draft'
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        self.assertEqual((bill.state, bill.amount_total), ('draft', 550))
        bill.action_post()
        self._check_pair(invoice, bill)

    def test_20_payment_journal_on_company(self):
        """Sổ cấu hình trên công ty nhận, cả hai chiều; sổ chọn riêng trên sổ nhật ký được ưu tiên hơn."""
        journals = {}
        for company in (self.service_company, self.mrp_company):
            journals[company] = self.env['account.journal'].with_company(company).create([
                {'name': name, 'code': code, 'type': 'bank', 'company_id': company.id}
                for name, code in (('Bank 2', 'BNK8'), ('Bank 3', 'BNK9'))])
            company.intercompany_payment_journal_id = journals[company][0]
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        payment = self._pay(bill, self.service_user, amount=100)
        self.assertEqual(payment.intercompany_payment_id.journal_id, journals[self.mrp_company][0])
        payment = self._pay(invoice, self.mrp_user, amount=100)
        self.assertEqual(payment.intercompany_payment_id.journal_id, journals[self.service_company][0])
        self.assertEqual((bill.amount_residual, invoice.amount_residual), (350, 350))
        payment.journal_id.intercompany_journal_id = journals[self.service_company][1]
        payment = self._pay(invoice, self.mrp_user, amount=100, journal_id=payment.journal_id.id)
        self.assertEqual(payment.intercompany_payment_id.journal_id, journals[self.service_company][1])
        # Sổ cấu hình đã lưu trữ thì quay về sổ cùng loại đầu tiên
        journals[self.mrp_company][0].active = False
        payment = self._pay(bill, self.service_user, amount=100)
        self.assertTrue(payment.intercompany_payment_id.journal_id.active)

    def test_21_company_form_payment_journal(self):
        with Form(self.mrp_company) as form:
            form.intercompany_payment_journal_id = self.env['account.journal'].search([
                ('company_id', '=', self.mrp_company.id), ('type', '=', 'bank')], limit=1)
        self.assertEqual(self.mrp_company.intercompany_payment_journal_id.company_id, self.mrp_company)

    def test_22_purchase_order_payments(self):
        """Tab thanh toán trên PO: kế toán thấy danh sách, nhân viên mua hàng chỉ thấy số tổng."""
        purchase, sale = self._create_orders((self.product, 5))
        other_purchase, other_sale = self._create_orders((self.product, 5))
        self.assertTrue(purchase.is_intercompany_order)
        self.assertEqual(purchase.intercompany_amount_billed, 0)
        invoices = self._customer_invoice(sale, [2]) | self._customer_invoice(sale, [3])
        for invoice in invoices:
            invoice.action_post()
        self._customer_invoice(other_sale).action_post()
        payment = self._pay(invoices[0].intercompany_move_id, self.service_user, amount=100)
        payment |= self._pay(invoices[1], self.mrp_user).intercompany_payment_id
        self.env.invalidate_all()
        self.assertEqual(purchase.intercompany_payment_ids, payment)
        self.assertFalse(other_purchase.intercompany_payment_ids)
        self.assertEqual(
            (purchase.intercompany_amount_billed, purchase.intercompany_amount_paid, purchase.intercompany_amount_due),
            (550, 430, 120))
        self.assertEqual(other_purchase.intercompany_amount_due, 550)

        buyer = new_test_user(
            self.env, login='ic_buyer', groups='purchase.group_purchase_user', company_id=self.service_company.id,
            company_ids=[Command.set(self.service_company.ids)])
        self.service_user.group_ids += self.env.ref('purchase.group_purchase_user')
        self.env.invalidate_all()
        form = Form(self._as(purchase, self.service_user))
        self.assertEqual(len(form.intercompany_payment_ids), 2)
        form = Form(self._as(purchase, buyer))
        self.assertEqual(form.intercompany_amount_paid, 430)
        self.assertNotIn('intercompany_payment_ids', form._view['fields'])

        supplier = self.env['res.partner'].create({'name': 'NCC khac'})
        purchase = self.env['purchase.order'].with_company(self.service_company).create({'partner_id': supplier.id})
        self.assertFalse(purchase.is_intercompany_order)

    def test_23_purchase_order_payments_without_entry(self):
        """Thanh toán gộp 2 PO chưa có bút toán (chờ đối soát): chia theo số còn nợ của từng PO."""
        orders = [self._create_orders((self.product, qty)) for qty in (2, 3)]
        bills = self.env['account.move']
        for _purchase, sale in orders:
            invoice = self._customer_invoice(sale)
            invoice.action_post()
            bills |= invoice.intercompany_move_id
        journal = self.env['account.journal'].search([
            ('company_id', '=', self.service_company.id), ('type', '=', 'bank')], limit=1)
        journal.outbound_payment_method_line_ids.payment_account_id = False
        # Bản cộng đồng luôn sinh bút toán; giả lập có app Kế toán
        with patch.object(self.env.registry['account.move'], '_get_invoice_in_payment_state', lambda self: 'in_payment'):
            payment = self._pay(bills, self.service_user, journal_id=journal.id, group_payment=True, amount=275)
        self.assertFalse(payment.move_id)
        self.env.invalidate_all()
        self.assertEqual([order.intercompany_amount_paid for order, _sale in orders], [110, 165])
        self.assertEqual([order.intercompany_amount_due for order, _sale in orders], [110, 165])

    def test_24_deposit_on_mrp_sale_order(self):
        """Đặt cọc trên SO sản xuất hiện ở tab thanh toán của PO, khớp hóa đơn rồi thì không tính hai lần."""
        purchase, sale = self._create_orders((self.product, 5))
        other_purchase, _other_sale = self._create_orders((self.product, 5))
        journal = self.env['account.journal'].search([
            ('company_id', '=', self.mrp_company.id), ('type', '=', 'bank')], limit=1)

        def amounts():
            self.env.invalidate_all()
            return (purchase.intercompany_amount_advance, purchase.intercompany_amount_billed,
                    purchase.intercompany_amount_paid, purchase.intercompany_amount_due)

        def deposit(amount, payment_type='inbound'):
            wizard = self.env['account.voucher.wizard'].with_company(self.mrp_company).with_context(
                active_ids=sale.ids, active_id=sale.id, active_model='sale.order').create({
                    'order_id': sale.id, 'journal_id': journal.id, 'amount_advance': amount,
                    'payment_type': payment_type, 'date': fields.Date.today()})
            known = sale.account_payment_ids
            wizard.make_advance_payment()
            return (sale.account_payment_ids - known).intercompany_payment_id

        payment = deposit(200)
        self.assertEqual(payment.company_id, self.service_company)
        self.assertEqual(amounts(), (200, 0, 0, 0))
        self.assertEqual(purchase.intercompany_payment_ids, payment)
        self.assertFalse(other_purchase.intercompany_payment_ids)
        refund = deposit(50, 'outbound')
        self.assertEqual(refund.payment_type, 'inbound')
        self.assertEqual(amounts()[0], 150)

        invoice = self._customer_invoice(sale)
        invoice.action_post()
        bill = invoice.intercompany_move_id
        line = payment.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'liability_payable')
        if not line.reconciled:
            bill.js_assign_outstanding_line(line.id)
        self.assertEqual(amounts(), (-50, 550, 200, 350))
        self.assertEqual(purchase.intercompany_payment_ids, payment | refund)

    def test_15_forms_for_single_company_user(self):
        """Người dùng chỉ thuộc một công ty vẫn mở được hóa đơn, thanh toán có chứng từ đối ứng."""
        _purchase, sale = self._create_orders((self.product, 5))
        invoice = self._customer_invoice(sale)
        invoice.action_post()
        payment = self._pay(invoice, self.mrp_user)
        self.env.invalidate_all()
        form = Form(self._as(invoice, self.mrp_user))
        self.assertIn('Tiny Thuong Mai', form.intercompany_move_name)
        form = Form(self._as(payment, self.mrp_user))
        self.assertIn('Tiny Thuong Mai', form.intercompany_payment_name)
