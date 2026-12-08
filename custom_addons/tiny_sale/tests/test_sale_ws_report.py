from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSaleWsReport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('vi_VN')
        cls.partner = cls.env['res.partner'].create({
            'name': 'KH sỉ', 'lang': 'en_US', 'email': 'ws@example.com', 'phone': '0909'})
        size = cls.env['product.attribute'].create({
            'name': 'Size', 'value_ids': [(0, 0, {'name': '8'}), (0, 0, {'name': '10'})]})
        tmpl = cls.env['product.template'].create({
            'name': 'Đầm', 'list_price': 875,
            'attribute_line_ids': [(0, 0, {'attribute_id': size.id, 'value_ids': [(6, 0, size.value_ids.ids)]})],
        })
        cls.variants = tmpl.product_variant_ids
        cls.variants.default_code = 'SS25-1602'
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.partner.id,
            'order_line': [
                (0, 0, {'product_id': cls.variants[0].id, 'product_uom_qty': 1, 'price_unit': 875, 'tax_ids': False}),
                (0, 0, {'product_id': cls.variants[1].id, 'product_uom_qty': 2, 'price_unit': 875, 'tax_ids': False}),
            ],
        })

    def _render(self, xmlid='tiny_sale.action_report_saleorder_ws'):
        html, _type = self.env['ir.actions.report']._render_qweb_html(xmlid, self.order.ids)
        return html.decode()

    def test_render_english(self):
        """Khách tiếng Anh: nhãn như mẫu, size theo biến thể; cọc/còn lại lấy từ đơn như mẫu báo giá gốc."""
        html = self._render()
        for text in ('Invoice No.', 'Est. Ship Date', 'Consignee', 'STYLE CODE', 'UNIT PRICE', 'QTY',
                     'Invoice Total', 'Balance', 'PAYMENT INFORMATION', 'BANK TRANSFER', 'Beneficiary Name',
                     'Shipping is quoted separately', 'Đầm', 'SIZE 8', 'SIZE 10', 'Deposit'):
            self.assertIn(text, html)
        self.assertIn('1,750.00', html)
        self.assertNotIn('Số báo giá', html)
        self.assertNotIn('(50%)', html)
        # Chưa cọc: total_advance = 0, còn lại = amount_residual (= tổng đơn)
        self.assertEqual(self.order.total_advance, 0)
        self.assertEqual(self.order.amount_residual, 2625)

    def test_render_vietnamese(self):
        self.partner.lang = 'vi_VN'
        html = self._render()
        for text in ('Số báo giá', 'Ngày giao dự kiến', 'Người nhận', 'MÃ MẪU', 'THÔNG TIN THANH TOÁN', 'Còn phải trả'):
            self.assertIn(text, html)
        self.assertNotIn('Invoice No.', html)

    def test_preview_button(self):
        action = self.order.action_preview_sale_order_ws()
        self.assertEqual(action['report_name'], 'tiny_sale.report_saleorder_ws_preview')
        self.assertIn('class="page tiny_preview_page"', self._render('tiny_sale.action_report_saleorder_ws_preview'))
        self.assertNotIn('class="page tiny_preview_page"', self._render())
