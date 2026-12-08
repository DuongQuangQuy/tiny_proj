import base64

from odoo.tests import TransactionCase, tagged

# PNG 1x1 đỏ
PNG = base64.b64encode(base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=='))


@tagged('post_install', '-at_install')
class TestSaleLineImage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'KH ảnh'})
        cls.product = cls.env['product.product'].create({'name': 'SP có ảnh', 'image_1920': PNG})
        cls.pattern = cls.env['product.product'].create({'name': 'Họa tiết', 'image_1920': PNG})
        cls.product_no_image = cls.env['product.product'].create({'name': 'SP không ảnh'})

    def test_create_without_onchange_fills_images(self):
        """Tạo dòng không qua onchange (như app điện thoại) vẫn có ảnh sản phẩm và ảnh họa tiết."""
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_pattern_id': self.pattern.id})],
        })
        line = order.order_line
        self.assertTrue(line.image_128)
        self.assertEqual(line.image_128, self.product.image_128)
        self.assertEqual(line.product_pattern_image, self.pattern.image_128)

    def test_change_product_updates_image(self):
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': self.product.id})],
        })
        line = order.order_line
        line.product_id = self.product_no_image
        self.assertFalse(line.image_128)
        line.product_id = self.product
        self.assertEqual(line.image_128, self.product.image_128)

    def test_explicit_image_kept(self):
        """Code truyền sẵn ảnh (như tạo SO liên công ty) thì giữ nguyên giá trị truyền vào."""
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {
                'product_id': self.product_no_image.id,
                'image_128': self.product.image_128,
            })],
        })
        self.assertEqual(order.order_line.image_128, self.product.image_128)
