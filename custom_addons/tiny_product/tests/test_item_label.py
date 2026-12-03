from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestItemLabel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref('base.USD')
        cls.usd.active = True
        size = cls.env['product.attribute'].create({
            'name': 'Size', 'value_ids': [(0, 0, {'name': '12'}), (0, 0, {'name': '14'})]})
        cls.template = cls.env['product.template'].create({
            'name': 'Đầm FW26', 'list_price': 100,
            'attribute_line_ids': [(0, 0, {'attribute_id': size.id, 'value_ids': [(6, 0, size.value_ids.ids)]})],
        })
        cls.variant_12, cls.variant_14 = cls.template.product_variant_ids.sorted(
            lambda v: v.product_template_attribute_value_ids.name)
        cls.variant_12.write({'default_code': 'FW26-2409', 'barcode': 'FW262409'})
        cls.variant_14.write({'default_code': 'FW26-2410', 'barcode': False})
        cls.pricelist = cls.env['product.pricelist'].create({
            'name': 'Giá USD', 'currency_id': cls.usd.id,
            'item_ids': [(0, 0, {'applied_on': '0_product_variant', 'product_id': cls.variant_12.id,
                                 'compute_price': 'fixed', 'fixed_price': 975})],
        })

    def _open_wizard(self, products):
        action = products.action_open_item_label()
        self.assertEqual(action['res_model'], 'tiny.product.item.label')
        return self.env['tiny.product.item.label'].with_context(action['context']).create(
            {'pricelist_id': self.pricelist.id})

    def test_01_label_values(self):
        """Tem in mã sản phẩm, thuộc tính, mã vạch và giá theo bảng giá chọn."""
        wizard = self._open_wizard(self.variant_12 | self.variant_14)
        self.assertEqual(wizard.line_ids.product_id, self.variant_12 | self.variant_14)
        self.assertEqual(wizard.line_ids.mapped('quantity'), [1, 1])
        # Mặc định 2 tem/hàng
        self.assertEqual(wizard.line_ids.mapped('labels_per_row'), ['2', '2'])
        line_12 = wizard.line_ids.filtered(lambda l: l.product_id == self.variant_12)
        line_14 = wizard.line_ids - line_12
        self.assertEqual(line_12._get_label_size(), 'Size 12')
        self.assertEqual(line_12._get_label_barcode(), 'FW262409')
        self.assertEqual(line_12._get_label_price(), '975 USD')
        # Không có mã vạch thì dùng mã sản phẩm
        self.assertEqual(line_14._get_label_barcode(), 'FW26-2410')

    def test_02_print_quantity(self):
        """Mỗi sản phẩm in đúng số tem đã nhập; dòng số lượng 0 bị bỏ."""
        wizard = self._open_wizard(self.variant_12 | self.variant_14)
        wizard.line_ids.filtered(lambda l: l.product_id == self.variant_12).quantity = 3
        wizard.line_ids.filtered(lambda l: l.product_id == self.variant_14).quantity = 0
        wizard.line_ids.labels_per_row = '2'
        action = wizard.action_print()
        self.assertEqual(action['report_name'], 'tiny_product.report_product_item_label')
        self.assertEqual(wizard.line_ids.product_id, self.variant_12)
        html = self.env['ir.actions.report']._render_qweb_html(
            'tiny_product.report_product_item_label', wizard.ids)[0].decode()
        self.assertEqual(html.count('class="o_tiny_item_label"'), 3)
        # Cuộn 2 hàng: 3 tem => 2 hàng (2 + 1)
        self.assertEqual([len(row) for row in wizard._get_label_rows()], [2, 1])
        self.assertEqual(html.count('class="o_tiny_item_row"'), 2)
        self.assertIn("font-family:'Barlow Semi Condensed'", html)
        self.assertIn('data:font/ttf;base64,', html)
        self.assertIn('FW26-2409', html)
        self.assertIn('Size 12', html)
        self.assertIn('975 USD', html)
        # Vùng in 70mm: tem 34 + khe 2 + tem 34, khổ trang 70 x 22
        self.assertIn('width:70mm;table-layout:fixed', html)
        self.assertNotIn('zoom:', html)
        paper = self.env.ref('tiny_product.paperformat_product_item_label')
        self.assertEqual((paper.page_width, paper.page_height), (70, 22))

    def test_03_print_requires_line(self):
        wizard = self._open_wizard(self.variant_12)
        wizard.line_ids.quantity = 0
        with self.assertRaises(UserError):
            wizard.action_print()

    def test_04_labels_per_row(self):
        """1 tem/hàng: mỗi tem một hàng phủ cả khổ; 2 tem/hàng: ghép cặp; trộn được trong một lần in."""
        wizard = self._open_wizard(self.variant_12 | self.variant_14)
        line_12 = wizard.line_ids.filtered(lambda l: l.product_id == self.variant_12)
        line_14 = wizard.line_ids - line_12
        line_12.write({'quantity': 2, 'labels_per_row': '1'})
        line_14.write({'quantity': 3, 'labels_per_row': '2'})
        rows = wizard._get_label_rows()
        self.assertEqual([len(row) for row in rows], [1, 1, 2, 1])
        self.assertEqual([row[0] for row in rows[:2]], [line_12, line_12])
        html = self.env['ir.actions.report']._render_qweb_html(
            'tiny_product.report_product_item_label', wizard.ids)[0].decode()
        self.assertEqual(html.count('o_tiny_item_label_full'), 2)
        self.assertEqual(html.count('class="o_tiny_item_label"'), 3)
        self.assertEqual(html.count('class="o_tiny_item_row"'), 4)
