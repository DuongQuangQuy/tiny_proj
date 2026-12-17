from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestApprovalDocuments(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Công ty của phiếu khác công ty mặc định của người duyệt, như thực tế thương mại / sản xuất
        cls.company = cls.env['res.company'].create({'name': 'SX test'})
        cls.env.user.company_ids |= cls.company
        companies = [Command.set((cls.env.company | cls.company).ids)]
        # Người duyệt chỉ là nhân viên thường: không có quyền Mua hàng, Kho
        cls.owner = new_test_user(cls.env, 'tiny_doc_owner', groups='base.group_user', company_ids=companies)
        cls.approver = new_test_user(cls.env, 'tiny_doc_approver', groups='base.group_user', company_ids=companies)
        cls.approver2 = new_test_user(cls.env, 'tiny_doc_approver2', groups='base.group_user', company_ids=companies)
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=(cls.company | cls.env.company).ids))
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.categories = {
            approval_type: cls.env['approval.category'].create({
                'name': approval_type,
                'approval_type': approval_type,
                'company_id': cls.company.id,
                'has_product': 'required',
                'has_quantity': 'required',
                'approver_ids': [Command.create({'user_id': cls.approver.id})],
            }) for approval_type in ('mrp_stock', 'mrp_replenishment')
        }
        cls.vendor_a, cls.vendor_b = cls.env['res.partner'].create([{'name': 'NCC A'}, {'name': 'NCC B'}])
        cls.product_a = cls._product('Vải A', cls.vendor_a, 5)
        cls.product_a2 = cls._product('Vải A2', cls.vendor_a, 6, min_qty=100)
        cls.product_b = cls._product('Vải B', cls.vendor_b, 7)
        cls.product_none = cls._product('Vải không NCC')

    @classmethod
    def _product(cls, name, vendor=None, price=0, min_qty=0, **vals):
        return cls.env['product.product'].create({
            'name': name, 'is_storable': True, 'company_id': False,
            'seller_ids': [Command.create({
                'partner_id': vendor.id, 'price': price, 'min_qty': min_qty})] if vendor else [],
            **vals,
        })

    def _request(self, approval_type, lines):
        request = self.env['approval.request'].with_company(self.company).create({
            'name': 'Phiếu %s' % approval_type,
            'category_id': self.categories[approval_type].id,
            'request_owner_id': self.owner.id,
            'product_line_ids': [Command.create({'product_id': p.id, 'quantity': q}) for p, q in lines],
        })
        request.action_confirm()
        return request

    def _approve(self, request, user=None):
        request.with_user(user or self.approver).with_context(allowed_company_ids=self.env.company.ids).action_approve()

    def _quants(self, product):
        return self.env['stock.quant'].search([
            ('product_id', '=', product.id), ('location_id', 'child_of', self.stock.id)])

    # ---- Mua hàng ----

    def test_purchase_creates_own_draft_orders(self):
        other = self.env['purchase.order'].create({'partner_id': self.vendor_a.id, 'company_id': self.company.id})
        request = self._request('mrp_stock', [(self.product_a, 3), (self.product_a2, 4), (self.product_b, 2)])
        self.assertFalse(request.purchase_order_count)
        self._approve(request)
        self.assertEqual(request.request_status, 'approved')
        orders = request.product_line_ids.purchase_order_line_id.order_id
        self.assertEqual(len(orders), 2)
        self.assertNotIn(other, orders)
        self.assertEqual(set(orders.mapped('state')), {'draft'})
        self.assertEqual(orders.company_id, self.company)
        self.assertEqual(orders.picking_type_id, self.warehouse.in_type_id)
        order_a = orders.filtered(lambda o: o.partner_id == self.vendor_a)
        self.assertEqual(order_a.origin, request.name)
        self.assertEqual(order_a.order_line.mapped('product_qty'), [3, 4])
        self.assertEqual(order_a.order_line[0].price_unit, 5)
        # Mua hàng không đụng tới tồn kho
        self.assertFalse(self._quants(self.product_a))
        self.assertFalse(request.stock_move_count)

    def test_purchase_same_product_twice(self):
        request = self._request('mrp_stock', [(self.product_a, 3), (self.product_a, 4)])
        self._approve(request)
        self.assertEqual(request.product_line_ids.purchase_order_line_id.mapped('product_qty'), [3, 4])
        self.assertEqual(len(request.product_line_ids.purchase_order_line_id.order_id), 1)

    def test_purchase_other_uom(self):
        dozen = self.env.ref('uom.product_uom_dozen')
        self.product_a.seller_ids.write({'product_uom_id': dozen.id, 'price': 120})
        request = self._request('mrp_stock', [(self.product_a, 24)])
        self._approve(request)
        line = request.product_line_ids.purchase_order_line_id
        self.assertEqual(line.product_uom_id._compute_quantity(line.product_qty, self.product_a.uom_id), 24)
        self.assertAlmostEqual(line.price_subtotal, 240)

    def test_purchase_without_vendor_blocks_approval(self):
        request = self._request('mrp_stock', [(self.product_a, 1), (self.product_none, 1)])
        with self.assertRaisesRegex(UserError, 'Vải không NCC'), self.cr.savepoint():
            self._approve(request)
        request.invalidate_recordset()
        self.assertEqual(request.request_status, 'pending')
        self.assertFalse(request.purchase_order_count)

    def test_purchase_waits_for_all_approvers(self):
        category = self.categories['mrp_stock']
        category.write({'approval_minimum': 2, 'approver_ids': [Command.create({'user_id': self.approver2.id})]})
        request = self._request('mrp_stock', [(self.product_a, 1)])
        self._approve(request)
        self.assertEqual(request.request_status, 'pending')
        self.assertFalse(request.purchase_order_count)
        self._approve(request, self.approver2)
        self.assertEqual(request.purchase_order_count, 1)

    def test_purchase_withdraw_then_approve_again(self):
        request = self._request('mrp_stock', [(self.product_a, 3)])
        self._approve(request)
        order = request.product_line_ids.purchase_order_line_id.order_id
        request.with_user(self.approver).action_withdraw()
        self.assertFalse(order.exists())
        self._approve(request)
        order = request.product_line_ids.purchase_order_line_id.order_id
        self.assertEqual(order.order_line.product_qty, 3)
        order.button_confirm()
        with self.assertRaises(UserError):
            request.with_user(self.approver).action_withdraw()

    def test_purchase_cancel_removes_draft_order(self):
        request = self._request('mrp_stock', [(self.product_a, 3), (self.product_a, 4)])
        self._approve(request)
        order = request.product_line_ids.purchase_order_line_id.order_id
        request.action_cancel()
        self.assertEqual(request.request_status, 'cancel')
        self.assertFalse(order.exists())

    # ---- Bổ sung hàng ----

    def test_replenishment_updates_existing_quant(self):
        shelf = self.env['stock.location'].create({
            'name': 'Kệ 1', 'location_id': self.stock.id, 'company_id': self.company.id})
        self.env['stock.quant']._update_available_quantity(self.product_a, shelf, 10)
        quant = self._quants(self.product_a)
        # Đang kiểm kê dở: số đã đếm không bị ghi đè
        quant.write({'inventory_quantity': 8, 'inventory_quantity_set': True})
        request = self._request('mrp_replenishment', [(self.product_a, 2.5)])
        self.assertEqual(quant.quantity, 10)
        self._approve(request)
        self.assertEqual(self._quants(self.product_a), quant)
        self.assertEqual(quant.quantity, 12.5)
        self.assertEqual(quant.inventory_quantity, 8)
        move = request.product_line_ids.stock_move_id
        self.assertTrue(move.is_inventory)
        self.assertEqual(move.state, 'done')
        self.assertEqual(move.company_id, self.company)
        # Bổ sung hàng không tạo PO
        self.assertFalse(request.purchase_order_count)

    def test_replenishment_creates_quant(self):
        # Không cần nhà cung cấp; hai dòng cùng sản phẩm thì cộng dồn
        request = self._request('mrp_replenishment', [(self.product_none, 5), (self.product_none, 1)])
        self._approve(request)
        quant = self._quants(self.product_none)
        self.assertEqual(len(quant), 1)
        self.assertEqual(quant.location_id, self.stock)
        self.assertEqual(quant.quantity, 6)
        self.assertEqual(request.stock_move_count, 2)

    def test_replenishment_uom(self):
        request = self._request('mrp_replenishment', [(self.product_a, 2)])
        request.product_line_ids.product_uom_id = self.env.ref('uom.product_uom_dozen')
        self._approve(request)
        self.assertEqual(self._quants(self.product_a).quantity, 24)

    def test_replenishment_lots(self):
        product = self._product('Vải lô', tracking='lot')
        lots = self.env['stock.lot'].create([{'name': n, 'product_id': product.id} for n in ('L1', 'L2')])
        self.env['stock.quant']._update_available_quantity(product, self.stock, 10, lot_id=lots[0])
        self._approve(self._request('mrp_replenishment', [(product, 1)]))
        self.assertEqual(self._quants(product).mapped('quantity'), [11])
        # Có hai lô: không đoán lô, cộng vào dòng không lô
        self.env['stock.quant']._update_available_quantity(product, self.stock, 10, lot_id=lots[1])
        self._approve(self._request('mrp_replenishment', [(product, 1)]))
        quants = self._quants(product)
        self.assertEqual(quants.filtered(lambda q: q.lot_id == lots[0]).quantity, 11)
        self.assertEqual(quants.filtered(lambda q: not q.lot_id).quantity, 1)

    def test_replenishment_not_storable_blocks(self):
        service = self._product('Dịch vụ', is_storable=False, type='service')
        request = self._request('mrp_replenishment', [(service, 1)])
        with self.assertRaises(UserError), self.cr.savepoint():
            self._approve(request)

    def test_replenishment_cannot_be_undone_or_doubled(self):
        request = self._request('mrp_replenishment', [(self.product_a, 5)])
        self._approve(request)
        self._approve(request)
        self.assertEqual(self._quants(self.product_a).quantity, 5)
        for user, method in ((self.approver, 'action_withdraw'), (self.approver, 'action_refuse'),
                             (self.owner, 'action_cancel')):
            with self.assertRaises(UserError), self.cr.savepoint():
                getattr(request.with_user(user), method)()

    def test_force_approval(self):
        self.approver.group_ids |= self.env.ref('approvals.group_approval_user')
        request = self._request('mrp_replenishment', [(self.product_a, 5)])
        request.with_user(self.approver)._action_force_approval()
        self.assertEqual(self._quants(self.product_a).quantity, 5)

    def test_refuse_creates_nothing(self):
        request = self._request('mrp_replenishment', [(self.product_a, 5)])
        request.with_user(self.approver).action_refuse()
        self.assertEqual(request.request_status, 'refused')
        self.assertFalse(self._quants(self.product_a))
