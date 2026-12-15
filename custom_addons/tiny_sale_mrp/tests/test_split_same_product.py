from odoo import Command
from odoo.tests import TransactionCase, tagged

from . import test_sale_estimate


@tagged('post_install', '-at_install')
class TestSplitSameProduct(TransactionCase):
    """Nhiều dòng SO dùng chung sản phẩm nhưng khác vải/số đo: không gộp trên PO, SO sản xuất và MO."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        test_sale_estimate.TestSaleEstimate._setup_estimate_data.__func__(cls)
        # Công ty thương mại không sản xuất: nhu cầu phát sinh thêm phải ra PO, không ra lệnh ở công ty thương mại
        cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.service_company.id)]).manufacture_to_resupply = False
        cls.fabric_b = cls.env['product.product'].create({
            'name': 'Vai B', 'type': 'consu', 'is_storable': True, 'company_id': False})

    def _create_order(self):
        estimate = test_sale_estimate.TestSaleEstimate._create_estimate(self)
        estimate.action_create_sale_order()
        order = estimate.sudo().sale_order_id.with_company(self.service_company)
        line = order.order_line
        line.write({'product_uom_qty': 1, 'product_size': 'S1'})
        order.order_line = [Command.create({
            'product_id': line.product_id.id,
            'product_uom_qty': qty,
            'price_unit': line.price_unit,
            'product_size': size,
            'code_fabric': fabric.id,
        }) for qty, size, fabric in ((2, 'S2', self.fabric_b), (3, 'S3', self.fabric))]
        return order

    def _mrp_orders(self, order):
        return self.env['sale.order'].sudo().search([
            ('purchase_multi_origin', 'in', order._get_purchase_orders().mapped('name'))])

    def _productions(self, order):
        return self.env['mrp.production'].sudo().search([('product_id', '=', order.order_line.product_id.id)])

    def test_01_lines_are_not_merged(self):
        order = self._create_order()
        order.action_confirm()
        expected = [(1, 'S1', self.fabric), (2, 'S2', self.fabric_b), (3, 'S3', self.fabric)]

        purchase = order._get_purchase_orders()
        self.assertEqual(len(purchase), 1)
        self.assertEqual(purchase.order_line.mapped('product_qty'), [1, 2, 3])

        mrp_order = self._mrp_orders(order)
        self.assertEqual(len(mrp_order), 1)
        self.assertEqual(
            [(line.product_uom_qty, line.product_size, line.code_fabric) for line in mrp_order.order_line], expected)

        productions = self._productions(order)
        self.assertEqual(productions.sale_line_id, mrp_order.order_line)
        self.assertEqual(sorted(
            (p.product_qty, p._get_mrp_sale_line().product_size) for p in productions),
            [(1, 'S1'), (2, 'S2'), (3, 'S3')])

    def test_02_increase_quantity_keeps_lines_apart(self):
        order = self._create_order()
        order.action_confirm()
        first, second = order.order_line[:2]
        first.product_uom_qty += 1
        second.product_uom_qty += 4
        draft = order._get_purchase_orders().filtered(lambda p: p.state == 'draft')
        self.assertEqual(
            [(line.move_dest_ids.sale_line_id, line.product_qty) for line in draft.order_line], [(first, 1), (second, 4)])
        # Tăng tiếp cùng dòng thì cộng vào đúng dòng PO nháp của nó
        second.product_uom_qty += 1
        self.assertEqual(draft.order_line.mapped('product_qty'), [1, 5])

    def test_03_manufacturing_order_follows_its_line(self):
        order = self._create_order()
        order.action_confirm()
        mrp_order = self._mrp_orders(order).with_company(self.mrp_company)
        second = mrp_order.order_line[1]
        # Tăng số lượng: chỉ lệnh của dòng đó tăng
        second.product_uom_qty = 5
        self.assertEqual(sorted(self._productions(order).mapped('product_qty')), [1, 3, 5])
        # Thêm dòng cùng sản phẩm vào SO sản xuất đã xác nhận: sinh lệnh riêng
        mrp_order.order_line = [Command.create({
            'product_id': second.product_id.id, 'product_uom_qty': 7, 'product_size': 'S4',
            'route_ids': [Command.set(second.route_ids.ids)]})]
        self.assertEqual(sorted(self._productions(order).mapped('product_qty')), [1, 3, 5, 7])
        self.assertEqual(self._productions(order).sale_line_id, mrp_order.order_line)

