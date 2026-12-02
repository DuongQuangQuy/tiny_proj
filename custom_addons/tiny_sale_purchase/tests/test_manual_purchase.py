import base64
import importlib.util
import os

from odoo.tests import TransactionCase, tagged

# Ảnh PNG 1x1 làm hình sản phẩm
PNG = base64.b64encode(base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='))


@tagged('post_install', '-at_install')
class TestManualPurchase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.service_company = env['res.company'].create({'name': 'Tiny Thuong Mai', 'is_service': True})
        cls.mrp_company = env['res.company'].create({'name': 'Tiny San Xuat', 'is_mrp': True})
        env['res.company'].search([('is_mrp', '=', True), ('id', '!=', cls.mrp_company.id)]).is_mrp = False
        cls.product = env['product.product'].create({
            'name': 'Sofa', 'type': 'consu', 'company_id': False, 'image_1920': PNG})
        cls.other_vendor = env['res.partner'].create({'name': 'NCC khac'})

    def _create_po(self, partner):
        return self.env['purchase.order'].with_company(self.service_company).create({
            'partner_id': partner.id,
            'company_id': self.service_company.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 2, 'price_unit': 100})],
        })

    def _mrp_order(self, purchase):
        return self.env['sale.order'].search([('purchase_multi_origin', '=', purchase.name)])

    def test_01_manual_po_fills_pattern_from_product(self):
        purchase = self._create_po(self.mrp_company.partner_id)
        purchase.button_confirm()
        order = self._mrp_order(purchase)
        self.assertEqual(order.company_id, self.mrp_company)
        self.assertEqual(purchase.sale_multi_origin, order.name)
        line = order.order_line
        self.assertEqual(line.product_pattern_id, self.product)
        self.assertTrue(line.image_128)
        self.assertEqual(line.image_128, self.product.image_128)
        self.assertEqual(line.product_pattern_image, self.product.image_128)

    def test_02_manual_po_other_vendor_creates_nothing(self):
        purchase = self._create_po(self.other_vendor)
        purchase.button_confirm()
        self.assertFalse(self._mrp_order(purchase))
        self.assertFalse(purchase.sale_multi_origin)

    def test_03_migration_fills_existing_order(self):
        purchase = self._create_po(self.mrp_company.partner_id)
        purchase.button_confirm()
        line = self._mrp_order(purchase).order_line
        line.write({'image_128': False, 'product_pattern_id': False, 'product_pattern_image': False})
        path = os.path.join(os.path.dirname(__file__), '..', 'migrations', '19.0.0.2', 'post-migrate.py')
        spec = importlib.util.spec_from_file_location('tiny_sale_purchase_migrate', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, '19.0.0.1')
        line.invalidate_recordset()
        self.assertEqual(line.product_pattern_id, self.product)
        self.assertEqual(line.image_128, self.product.image_128)
        self.assertEqual(line.product_pattern_image, self.product.image_128)
