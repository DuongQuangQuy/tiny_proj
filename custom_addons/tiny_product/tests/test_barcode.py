import random
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.tools.barcode import get_barcode_check_digit


@tagged('post_install', '-at_install')
class TestProductBarcode(TransactionCase):

    def _assert_valid(self, barcode):
        self.assertEqual(len(barcode), 13)
        self.assertTrue(barcode.isdigit())
        self.assertNotEqual(barcode[0], '0')
        self.assertEqual(int(barcode[-1]), get_barcode_check_digit(barcode))

    def test_01_create_generates_barcode(self):
        """Tạo sản phẩm (cả biến thể) chưa có barcode thì tự sinh 13 số, không trùng nhau."""
        size = self.env['product.attribute'].create({
            'name': 'Size', 'value_ids': [(0, 0, {'name': 'S'}), (0, 0, {'name': 'M'}), (0, 0, {'name': 'L'})]})
        template = self.env['product.template'].create({
            'name': 'Áo test barcode',
            'attribute_line_ids': [(0, 0, {'attribute_id': size.id, 'value_ids': [(6, 0, size.value_ids.ids)]})],
        })
        barcodes = template.product_variant_ids.mapped('barcode')
        self.assertEqual(len(barcodes), 3)
        self.assertEqual(len(set(barcodes)), 3)
        for barcode in barcodes:
            self._assert_valid(barcode)

    def test_02_keep_given_barcode(self):
        """Barcode nhập sẵn thì giữ nguyên; context skip_auto_barcode tắt việc tự sinh."""
        product = self.env['product.product'].create({'name': 'Có sẵn', 'barcode': 'ABC123'})
        self.assertEqual(product.barcode, 'ABC123')
        product = self.env['product.product'].with_context(skip_auto_barcode=True).create({'name': 'Không sinh'})
        self.assertFalse(product.barcode)

    def test_03_skip_existing_barcodes(self):
        """Số sinh ra trùng barcode đã có thì bỏ và sinh lại."""
        Product = self.env['product.product']
        existing = Product.create({'name': 'Đã có'}).barcode
        # 12 lần gọi đầu dựng lại đúng barcode đã có, sau đó ra số khác
        digits = [int(d) for d in existing[:12]] + [7] * 12
        with patch.object(random.SystemRandom, 'randint', side_effect=digits) as mocked:
            [barcode] = Product._generate_unique_barcodes(1)
        self.assertEqual(mocked.call_count, 24)
        self.assertNotEqual(barcode, existing)
        self._assert_valid(barcode)

    def test_04_action_generate_barcode(self):
        """Hành động Sinh barcode chỉ điền cho sản phẩm chưa có, gọi được từ mẫu sản phẩm."""
        Product = self.env['product.product'].with_context(skip_auto_barcode=True)
        empty = Product.create({'name': 'Cũ 1'})
        keep = Product.create({'name': 'Cũ 2', 'barcode': 'KEEP001'})
        (empty | keep).action_generate_barcode()
        self._assert_valid(empty.barcode)
        self.assertEqual(keep.barcode, 'KEEP001')

        archived = Product.create({'name': 'Cũ 3', 'active': False})
        archived.product_tmpl_id.action_generate_barcode()
        self._assert_valid(archived.barcode)
