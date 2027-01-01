from odoo import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestSyncDeliveryReceipt(TransactionCase):
    """Phiếu giao của công ty sản xuất tự xác nhận phiếu nhận của công ty thương mại."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.service_company = env['res.company'].create({
            'name': 'Tiny Thuong Mai', 'is_service': True, 'sync_delivery_receipt': True})
        cls.mrp_company = env['res.company'].create({'name': 'Tiny San Xuat', 'is_mrp': True})
        env['res.company'].search([('is_mrp', '=', True), ('id', '!=', cls.mrp_company.id)]).is_mrp = False
        service_wh = env['stock.warehouse'].search([('company_id', '=', cls.service_company.id)], limit=1)
        cls.mrp_wh = env['stock.warehouse'].search([('company_id', '=', cls.mrp_company.id)], limit=1)
        # Dòng SO sản xuất luôn lấy route is_mrp: ở đây giao từ tồn kho, không cần lệnh sản xuất
        env['stock.route'].search([('is_mrp', '=', True)]).is_mrp = False
        cls.mrp_wh.delivery_route_id.is_mrp = True

        mto_route = env.ref('stock.route_warehouse0_mto')
        mto_route.active = True
        cls.product, cls.product_b = env['product.product'].create([{
            'name': name, 'type': 'consu', 'is_storable': True, 'company_id': False,
            'route_ids': [Command.set((mto_route | service_wh.buy_pull_id.route_id).ids)],
            'seller_ids': [Command.create({'partner_id': cls.mrp_company.partner_id.id, 'price': 10, 'company_id': False})],
        } for name in ('Dam', 'Vay')])
        for product in cls.product | cls.product_b:
            env['stock.quant'].with_company(cls.mrp_company)._update_available_quantity(
                product, cls.mrp_wh.lot_stock_id, 100)
        cls.customer = env['res.partner'].create({'name': 'Khach le'})
        # Thủ kho chỉ thuộc công ty sản xuất
        cls.stock_user = new_test_user(
            env, login='mrp_stock_user', groups='stock.group_stock_user',
            company_id=cls.mrp_company.id, company_ids=[Command.set(cls.mrp_company.ids)])

    def _confirm_order(self, *lines):
        order = self.env['sale.order'].with_company(self.service_company).create({
            'partner_id': self.customer.id,
            'company_id': self.service_company.id,
            'order_line': [Command.create({
                'product_id': product.id, 'product_uom_qty': qty, 'price_unit': 100}) for product, qty in lines],
        })
        order.action_confirm()
        purchase = order._get_purchase_orders()
        self.assertEqual(len(purchase), 1)
        mrp_order = self.env['sale.order'].search([('purchase_multi_origin', '=', purchase.name)])
        self.assertEqual(len(mrp_order), 1)
        return order, purchase, mrp_order

    def _open(self, pickings):
        return pickings.filtered(lambda p: p.state not in ('done', 'cancel'))

    def _validate(self, picking, quantities, backorder=None):
        """Thủ kho công ty sản xuất nhập số lượng và bấm Xác nhận, trả lời wizard giao bù nếu có."""
        picking = picking.with_user(self.stock_user).with_context(allowed_company_ids=self.mrp_company.ids)
        for move, qty in zip(picking.move_ids.sorted('id'), quantities, strict=True):
            move.quantity = qty
            move.picked = bool(qty)
        action = picking.button_validate()
        if backorder is None:
            self.assertIs(action, True)
        else:
            wizard = Form.from_action(picking.env, action).save()
            wizard.process() if backorder else wizard.process_cancel_backorder()
        self.assertEqual(picking.state, 'done')

    def _done_quantities(self, picking):
        return picking.move_ids.sorted('id').mapped(lambda m: m.quantity if m.state == 'done' else 0)

    def test_01_full_delivery(self):
        order, purchase, mrp_order = self._confirm_order((self.product, 5), (self.product_b, 2))
        self.assertEqual(mrp_order.order_line.purchase_line_multi_origin_id, purchase.order_line)
        self._validate(mrp_order.picking_ids, [5, 2])
        self.assertEqual(purchase.picking_ids.state, 'done')
        self.assertEqual(purchase.order_line.mapped('qty_received'), [5, 2])
        # Hàng về kho thương mại thì phiếu giao cho khách sẵn sàng, không tự giao
        self.assertEqual(order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing').state, 'assigned')
        # Hàng qua kho trung chuyển không bị lệch
        transit = purchase.picking_ids.location_id
        self.assertEqual(sum(self.env['stock.quant'].search([
            ('location_id', '=', transit.id), ('product_id', '=', self.product.id)]).mapped('quantity')), 0)

    def test_02_partial_with_backorder(self):
        _order, purchase, mrp_order = self._confirm_order((self.product, 5), (self.product_b, 2))
        self._validate(mrp_order.picking_ids, [3, 0], backorder=True)
        receipt = purchase.picking_ids.filtered(lambda p: p.state == 'done')
        receipt_backorder = purchase.picking_ids - receipt
        self.assertEqual(receipt_backorder.backorder_id, receipt)
        self.assertEqual(self._open(receipt_backorder), receipt_backorder)
        self.assertEqual(purchase.order_line.mapped('qty_received'), [3, 0])
        self.assertEqual(sorted(receipt_backorder.move_ids.mapped('product_uom_qty')), [2, 2])
        # Phiếu giao bù cũng đồng bộ sang phiếu nhận bù
        self._validate(self._open(mrp_order.picking_ids), [2, 2])
        self.assertEqual(set(purchase.picking_ids.mapped('state')), {'done'})
        self.assertEqual(len(purchase.picking_ids), 2)
        self.assertEqual(purchase.order_line.mapped('qty_received'), [5, 2])

    def test_03_partial_without_backorder(self):
        _order, purchase, mrp_order = self._confirm_order((self.product, 5), (self.product_b, 2))
        self._validate(mrp_order.picking_ids, [3, 0], backorder=False)
        self.assertEqual(len(mrp_order.picking_ids), 1)
        self.assertEqual(len(purchase.picking_ids), 1)
        self.assertEqual(purchase.picking_ids.state, 'done')
        self.assertEqual(purchase.order_line.mapped('qty_received'), [3, 0])

    def test_04_backorder_then_close(self):
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        self._validate(mrp_order.picking_ids, [2], backorder=True)
        self._validate(self._open(mrp_order.picking_ids), [1], backorder=False)
        self.assertEqual(len(purchase.picking_ids), 2)
        self.assertFalse(self._open(purchase.picking_ids))
        self.assertEqual(purchase.order_line.qty_received, 3)

    def test_05_over_delivery(self):
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        self._validate(mrp_order.picking_ids, [6])
        self.assertEqual(purchase.picking_ids.state, 'done')
        self.assertEqual(purchase.order_line.qty_received, 6)

    def test_06_disabled(self):
        self.service_company.sync_delivery_receipt = False
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        self._validate(mrp_order.picking_ids, [5])
        self.assertEqual(self._open(purchase.picking_ids), purchase.picking_ids)
        self.assertEqual(purchase.order_line.qty_received, 0)

    def test_07_same_product_lines(self):
        """Hai dòng cùng sản phẩm: số lượng vào đúng dòng, kể cả đơn cũ chưa có liên kết dòng."""
        for linked in (True, False):
            with self.subTest(linked=linked):
                _order, purchase, mrp_order = self._confirm_order((self.product, 5), (self.product, 3))
                if not linked:
                    mrp_order.order_line.purchase_line_multi_origin_id = False
                self._validate(mrp_order.picking_ids, [1, 3], backorder=True)
                self.assertEqual(purchase.order_line.mapped('qty_received'), [1, 3])
                self.assertEqual(self._open(purchase.picking_ids).move_ids.product_uom_qty, 4)

    def test_08_split_delivery_closed_short(self):
        """Phiếu giao tách làm hai: đóng thiếu một phiếu chỉ bỏ phần thiếu đó, phần của phiếu kia vẫn chờ nhận."""
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        first = mrp_order.picking_ids
        first.move_ids.quantity = 3
        first.action_split_transfer()
        second = mrp_order.picking_ids - first
        self._validate(first, [1], backorder=False)
        self.assertEqual(purchase.order_line.qty_received, 1)
        self.assertEqual(self._open(purchase.picking_ids).move_ids.product_uom_qty, 2)
        self._validate(second, [2])
        self.assertFalse(self._open(purchase.picking_ids))
        self.assertEqual(purchase.order_line.qty_received, 3)

    def test_09_receipt_already_done(self):
        """Phiếu nhận đã xác nhận tay: phiếu giao vẫn xong, chỉ ghi chú để kiểm tra."""
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        receipt = purchase.picking_ids.with_company(self.service_company)
        receipt.move_ids.quantity = 5
        receipt.button_validate()
        self._validate(mrp_order.picking_ids, [5])
        self.assertEqual(purchase.order_line.qty_received, 5)
        self.assertTrue(mrp_order.picking_ids.message_ids.filtered(lambda m: purchase.name in (m.body or '')))

    def test_10_manual_purchase_and_lots(self):
        """PO tạo tay ở công ty thương mại, sản phẩm theo lô."""
        product = self.env['product.product'].create({
            'name': 'Vai lo', 'type': 'consu', 'is_storable': True, 'tracking': 'lot', 'company_id': False})
        lots = self.env['stock.lot'].create([
            {'name': name, 'product_id': product.id, 'company_id': company.id if company else False}
            for name, company in (('LO-1', self.mrp_company), ('LO-2', False))])
        for lot in lots:
            self.env['stock.quant']._update_available_quantity(product, self.mrp_wh.lot_stock_id, 2, lot_id=lot)
        purchase = self.env['purchase.order'].with_company(self.service_company).create({
            'partner_id': self.mrp_company.partner_id.id,
            'company_id': self.service_company.id,
            'order_line': [Command.create({'product_id': product.id, 'product_qty': 4, 'price_unit': 10})],
        })
        purchase.button_confirm()
        delivery = self.env['sale.order'].search([('purchase_multi_origin', '=', purchase.name)]).picking_ids
        delivery.action_assign()
        self._validate(delivery, [4])
        self.assertEqual(purchase.picking_ids.state, 'done')
        self.assertEqual(
            sorted((line.lot_id.name, line.quantity) for line in purchase.picking_ids.move_line_ids),
            [('LO-1', 2), ('LO-2', 2)])

    def test_11_return_is_not_synchronized(self):
        _order, purchase, mrp_order = self._confirm_order((self.product, 5))
        delivery = mrp_order.picking_ids
        self._validate(delivery, [3], backorder=True)
        wizard = Form(self.env['stock.return.picking'].with_company(self.mrp_company).with_context(
            active_id=delivery.id, active_ids=delivery.ids, active_model='stock.picking')).save()
        wizard.product_return_moves.quantity = 1
        returned = self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
        returned.move_ids.quantity = 1
        returned.button_validate()
        self.assertEqual(returned.state, 'done')
        self.assertEqual(purchase.order_line.qty_received, 3)
        self.assertEqual(self._open(purchase.picking_ids).move_ids.product_uom_qty, 2)

    def test_origin_partner(self):
        """SO công ty sản xuất hiện khách của đơn gốc, kể cả với người chỉ thuộc công ty sản xuất."""
        self.customer.company_id = self.service_company
        order, _purchase, mrp_order = self._confirm_order((self.product, 1))
        self.assertEqual(mrp_order.partner_id, self.service_company.partner_id)
        self.assertEqual(mrp_order.origin_partner_id, self.customer)
        self.assertFalse(order.origin_partner_id)

        sale_user = new_test_user(
            self.env, login='mrp_sale_user', groups='sales_team.group_sale_salesman_all_leads',
            company_id=self.mrp_company.id, company_ids=[Command.set(self.mrp_company.ids)])
        self.env.flush_all()
        self.env.invalidate_all()
        orders = self.env['sale.order'].with_user(sale_user).with_context(allowed_company_ids=self.mrp_company.ids)
        result = orders.web_search_read(
            [('origin_partner_id', 'ilike', 'Khach le')], {'origin_partner_id': {'fields': {'display_name': {}}}})
        self.assertEqual([r['id'] for r in result['records']], mrp_order.ids)
        self.assertIn('Khach le', result['records'][0]['origin_partner_id']['display_name'])
        form = orders.browse(mrp_order.id).web_read({'origin_partner_id': {'fields': {'display_name': {}}}})
        self.assertIn('Khach le', form[0]['origin_partner_id']['display_name'])
        groups = orders.web_read_group([('id', '=', mrp_order.id)], ['origin_partner_id'])
        self.assertEqual(groups['groups'][0]['origin_partner_id'][0], self.customer.id)

    def test_origin_partner_manual_purchase(self):
        """PO tạo tay không có đơn gốc thì không có khách."""
        purchase = self.env['purchase.order'].with_company(self.service_company).create({
            'partner_id': self.mrp_company.partner_id.id,
            'company_id': self.service_company.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_qty': 1, 'price_unit': 10})],
        })
        purchase.button_confirm()
        mrp_order = self.env['sale.order'].search([('purchase_multi_origin', '=', purchase.name)])
        self.assertEqual(len(mrp_order), 1)
        self.assertFalse(mrp_order.origin_partner_id)
