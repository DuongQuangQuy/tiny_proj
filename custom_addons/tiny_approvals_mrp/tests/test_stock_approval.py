import re

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestStockApproval(HttpCase):

    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.company.is_mrp = True
        groups = [self.env.ref('base.group_user').id]
        self.stock_user = self.env['res.users'].create({
            'name': 'Kho test duyệt', 'login': 'tiny_stock_appr', 'password': 'tiny_stock_appr',
            'group_ids': [(6, 0, groups)], 'is_mrp_stock': True})
        self.other_user = self.env['res.users'].create({
            'name': 'Không phải kho', 'login': 'tiny_not_stock', 'password': 'tiny_not_stock',
            'group_ids': [(6, 0, groups)]})
        self.approver = self.env['res.users'].create({
            'name': 'Người duyệt test', 'login': 'tiny_approver', 'password': 'tiny_approver',
            'group_ids': [(6, 0, groups + [self.env.ref('approvals.group_approval_user').id])]})
        self.category = self.env['approval.category'].create({
            'name': 'Phê duyệt mua hàng MRP test',
            'approval_type': 'mrp_stock',
            'company_id': self.company.id,
            'has_product': 'required',
            'has_quantity': 'required',
            'approver_ids': [(0, 0, {'user_id': self.approver.id})],
        })
        self.replenishment_category = self.env['approval.category'].create({
            'name': 'Phê duyệt bổ sung hàng test',
            'approval_type': 'mrp_replenishment',
            'company_id': self.company.id,
            'has_product': 'required',
            'has_quantity': 'required',
            'approver_ids': [(0, 0, {'user_id': self.approver.id})],
        })
        self.product = self.env['product.product'].create({'name': 'Vải bổ sung test', 'is_storable': True})

    def _post(self, url, page_url, data):
        page = self.url_open(page_url)
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.url_open(url, data=dict(data, csrf_token=token))

    def _approver_messages(self, approval):
        return approval.message_ids.filtered(lambda m: self.approver.partner_id in m.partner_ids)

    def test_01_create_without_production_notifies_approver(self):
        self.authenticate('tiny_stock_appr', 'tiny_stock_appr')
        page = self.url_open('/my/approvals')
        self.assertIn('action="/my/approvals/create"', page.text)
        res = self._post('/my/approvals/create', '/my/approvals', {
            'product_ids[]': [self.product.id, ''],
            'descriptions[]': ['Mua thêm', ''],
            'quantities[]': ['2.5', '1'],
        })
        self.assertEqual(res.status_code, 200)
        approval = self.env['approval.request'].search([('request_owner_id', '=', self.stock_user.id)])
        self.assertEqual(len(approval), 1)
        self.assertFalse(approval.mrp_production_id)
        self.assertEqual(approval.approval_type, 'mrp_replenishment')
        self.assertIn('/my/approvals/%d' % approval.id, self.url_open('/my/approvals').text)
        self.assertEqual(approval.request_status, 'pending')
        self.assertEqual(approval.product_line_ids.product_id, self.product)
        self.assertEqual(approval.product_line_ids.quantity, 2.5)
        self.assertEqual(len(self._approver_messages(approval)), 1)

    def test_01b_choose_other_type(self):
        """Loại mặc định theo nút, user đổi lại được ở cả hai trang; loại lạ bị từ chối."""
        self.authenticate('tiny_stock_appr', 'tiny_stock_appr')
        Approval = self.env['approval.request']
        domain = [('request_owner_id', '=', self.stock_user.id)]
        lines = {'product_ids[]': [self.product.id], 'descriptions[]': [''], 'quantities[]': ['1']}
        selected = r'<option value="%s" selected="[^"]*">'
        self.assertRegex(self.url_open('/my/approvals').text, selected % 'mrp_replenishment')
        self._post('/my/approvals/create', '/my/approvals', dict(lines, approval_type='mrp_stock'))
        approval = Approval.search(domain)
        self.assertEqual(approval.approval_type, 'mrp_stock')
        self.assertEqual(approval.category_id, self.category)

        production = self.env['mrp.production'].create({
            'product_id': self.env['product.product'].create({'name': 'Áo test', 'is_storable': True}).id,
            'product_qty': 1,
            'user_mrp_stock_ids': [(6, 0, self.stock_user.ids)],
        })
        url = '/my/productions/%d' % production.id
        self.assertRegex(self.url_open(url).text, selected % 'mrp_stock')
        self._post(url + '/action', url, dict(lines, action='request_stock_approval', approval_type='mrp_replenishment'))
        approval = Approval.search(domain) - approval
        self.assertEqual(approval.approval_type, 'mrp_replenishment')
        self.assertEqual(approval.mrp_production_id, production)

        self._post('/my/approvals/create', '/my/approvals', dict(lines, approval_type='purchase'))
        self.assertEqual(Approval.search_count(domain), 2)

    def test_01c_note(self):
        """Ghi chú của người yêu cầu lưu vào phiếu, giữ xuống dòng, không nhận HTML; bỏ trống thì không lưu."""
        self.authenticate('tiny_stock_appr', 'tiny_stock_appr')
        domain = [('request_owner_id', '=', self.stock_user.id)]
        lines = {'product_ids[]': [self.product.id], 'descriptions[]': [''], 'quantities[]': ['1']}
        self.assertIn('name="note"', self.url_open('/my/approvals').text)
        res = self._post('/my/approvals/create', '/my/approvals', dict(lines, note='Cần gấp <b>x</b>\nGiao kho 2'))
        approval = self.env['approval.request'].search(domain)
        self.assertIn('Cần gấp &lt;b&gt;x&lt;/b&gt;<br', approval.reason)
        self.assertIn('Giao kho 2', res.text)
        self._post('/my/approvals/create', '/my/approvals', dict(lines, note='  '))
        self.assertFalse((self.env['approval.request'].search(domain) - approval).reason)

    def test_02_not_stock_user_cannot_create(self):
        self.authenticate('tiny_not_stock', 'tiny_not_stock')
        page = self.url_open('/my/approvals')
        self.assertNotIn('action="/my/approvals/create"', page.text)
        # Trang này không có form cho người không phải kho: lấy csrf từ trang tài khoản
        res = self._post('/my/approvals/create', '/my/account', {
            'product_ids[]': [self.product.id], 'descriptions[]': [''], 'quantities[]': ['1']})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.env['approval.request'].search([('request_owner_id', '=', self.other_user.id)]))

    def test_03_empty_lines_rejected(self):
        self.authenticate('tiny_stock_appr', 'tiny_stock_appr')
        res = self._post('/my/approvals/create', '/my/approvals', {
            'product_ids[]': [''], 'descriptions[]': [''], 'quantities[]': ['1']})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.env['approval.request'].search([('request_owner_id', '=', self.stock_user.id)]))

    def test_04_backend_submit_notifies_approver(self):
        approval = self.env['approval.request'].create({
            'name': 'Phiếu backend',
            'category_id': self.category.id,
            'request_owner_id': self.stock_user.id,
            'product_line_ids': [(0, 0, {'product_id': self.product.id, 'quantity': 3})],
        })
        self.assertFalse(self._approver_messages(approval))
        approval.action_confirm()
        self.assertEqual(len(self._approver_messages(approval)), 1)
        # Đưa về nháp rồi nộp lại: người duyệt được nhắn lại
        approval.action_draft()
        approval.action_confirm()
        self.assertEqual(len(self._approver_messages(approval)), 2)

    def test_05_backend_back_to_draft(self):
        """Người duyệt thường (không phải quản lý phê duyệt) đưa phiếu về nháp, sửa/xoá dòng rồi nộp lại."""
        self.approver.group_ids = self.env.ref('base.group_user')
        approver2 = self.approver.copy({'name': 'Người duyệt 2', 'login': 'tiny_approver2'})
        for category in self.category | self.replenishment_category:
            category.write({'approval_minimum': 2, 'approver_ids': [(0, 0, {'user_id': approver2.id})]})
            approval = self.env['approval.request'].create({
                'name': 'Phiếu sửa lại',
                'category_id': category.id,
                'request_owner_id': self.stock_user.id,
                'product_line_ids': [(0, 0, {'product_id': self.product.id, 'quantity': q}) for q in (3, 4)],
            })
            approval.action_confirm()
            self.assertEqual(len(approval.activity_ids), 2)
            as_approver = approval.with_user(self.approver)
            as_approver.action_mrp_draft()
            self.assertEqual(approval.request_status, 'new')
            self.assertFalse(approval.activity_ids)
            as_approver.write({'product_line_ids': [
                (1, approval.product_line_ids[0].id, {'quantity': 5}), (2, approval.product_line_ids[1].id, 0)]})
            self.assertEqual(approval.product_line_ids.mapped('quantity'), [5])
            as_approver.action_confirm()
            self.assertEqual(approval.request_status, 'pending')
            self.assertEqual(len(approval.activity_ids), 2)
            # Bị từ chối: người yêu cầu cũng đưa về nháp được, người ngoài thì không
            as_approver.action_refuse()
            with self.assertRaises(AccessError):
                approval.with_user(self.other_user).action_mrp_draft()
            approval.with_user(self.stock_user).action_mrp_draft()
            self.assertEqual(approval.request_status, 'new')
            # Đang nháp thì không có gì để đưa về
            with self.assertRaises(UserError):
                as_approver.action_mrp_draft()
