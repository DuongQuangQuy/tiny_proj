import re

from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestMaterialSupplement(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.admin.is_mrp_stock = False
        cls.worker = new_test_user(cls.env, login='sup_worker', password='sup_worker',
                                   groups='base.group_user,mrp.group_mrp_user', name='Thợ may test')
        cls.stock_user = new_test_user(cls.env, login='sup_stock', password='sup_stock',
                                       groups='base.group_user,mrp.group_mrp_user', name='Kho test')
        cls.stock_user.is_mrp_stock = True
        product = cls.env['product.product'].create({'name': 'Áo xuất bù', 'is_storable': True})
        cls.fabric = cls.env['product.product'].create({'name': 'Vải xuất bù', 'is_storable': True})
        cls.button = cls.env['product.product'].create({'name': 'Nút xuất bù', 'is_storable': True})
        cls.other_product = cls.env['product.product'].create({'name': 'Ngoài lệnh', 'is_storable': True})
        cls.service = cls.env['product.product'].create({'name': 'Dịch vụ xuất bù', 'type': 'service'})
        workcenter = cls.env['mrp.workcenter'].create({
            'name': 'Khu may xuất bù', 'code': 'SUP_MAY',
            'user_mrp_ids': [(6, 0, (cls.admin | cls.worker).ids)]})
        bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1,
            'bom_line_ids': [(0, 0, {'product_id': cls.fabric.id, 'product_qty': 2}),
                             (0, 0, {'product_id': cls.button.id, 'product_qty': 5})],
            'operation_ids': [(0, 0, {'name': 'May', 'workcenter_id': workcenter.id})],
        })
        cls.production = cls.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1, 'bom_id': bom.id})
        cls.production.action_confirm()
        cls.workorder = cls.production.workorder_ids

    def _csrf(self, html):
        return re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', html).group(1)

    def _create_slip(self, csrf, **data):
        payload = {'csrf_token': csrf, 'reason': 'Cắt hỏng 1 thân trước', 'employee_user_id': self.worker.id,
                   'product_id': [self.fabric.id, '', self.button.id, self.other_product.id],
                   'quantity': ['1,5', '', '3', '']}
        payload.update(data)
        return self.url_open(f'/my/workorders/{self.workorder.id}/supplement/create', data=payload)

    def test_01_create_from_workorder_portal(self):
        """Công đoạn tạo phiếu xuất bù sau khi kho xác nhận, phiếu lưu công đoạn, MO, người tạo, NV, dòng NVL."""
        self.authenticate('admin', 'admin')
        new_url = f'/my/workorders/{self.workorder.id}/supplement/new'
        # Kho chưa xác nhận: không có nút, vào thẳng link thì quay về công đoạn
        self.assertNotIn(new_url, self.url_open(f'/my/workorders/{self.workorder.id}').text)
        self.assertNotIn('supplement/create', self.url_open(new_url).text)

        self.production.action_confirm_stock()
        self.assertIn(new_url, self.url_open(f'/my/workorders/{self.workorder.id}').text)
        # Dòng NVL số lượng 0 trên lệnh không điền sẵn
        self.production.move_raw_ids.filtered(lambda m: m.product_id == self.button).product_uom_qty = 0
        form = self.url_open(new_url).text
        self.assertNotIn('name="employee_user_id"', form)
        prefilled = re.findall(r'<input[^>]*class="o_product_id"[^>]*value="(\d*)"', form)
        self.assertEqual(prefilled, [str(self.fabric.id)])
        self.assertIn('Trên lệnh: 2', form)
        # Ô tìm kiếm có cả NVL ngoài lệnh, không có dịch vụ
        self.assertIn('Ngoài lệnh', form)
        self.assertNotIn('Dịch vụ xuất bù', form)
        self.assertIn('o_remove_line', form)

        response = self._create_slip(self._csrf(form))
        self.assertEqual(response.status_code, 200)
        slip = self.env['mrp.material.supplement'].search([('workorder_id', '=', self.workorder.id)])
        self.assertEqual(len(slip), 1)
        self.assertTrue(slip.name.startswith('XBNVL/'))
        self.assertEqual(slip.production_id, self.production)
        self.assertEqual(slip.user_id, self.admin)
        # Gửi kèm employee_user_id khác cũng bị bỏ qua: nhân viên luôn là người tạo phiếu
        self.assertEqual(slip.employee_user_id, self.admin)
        self.assertEqual(slip.reason, 'Cắt hỏng 1 thân trước')
        self.assertEqual(slip.state, 'draft')
        self.assertEqual(sorted((line.product_id.name, line.quantity) for line in slip.line_ids),
                         [('Nút xuất bù', 3.0), ('Vải xuất bù', 1.5)])
        self.assertTrue(response.url.endswith(f'/my/material-supplements/{slip.id}'))
        # Người tạo không phải kho: không có nút xác nhận
        self.assertNotIn(f'/my/material-supplements/{slip.id}/confirm', response.text)
        self.assertEqual(self.production.supplement_count, 1)

    def test_02_create_errors(self):
        """Thiếu lý do, NVL ngoài lệnh, không có dòng NVL đều báo lỗi và không tạo phiếu."""
        self.production.action_confirm_stock()
        self.authenticate('admin', 'admin')
        csrf = self._csrf(self.url_open(f'/my/workorders/{self.workorder.id}/supplement/new').text)
        for data in ({'reason': '  '},
                     {'product_id': [self.service.id], 'quantity': ['1']},
                     {'product_id': [''], 'quantity': ['2']},
                     {'product_id': [self.fabric.id], 'quantity': ['']},
                     {'product_id': [self.fabric.id], 'quantity': ['0']}):
            response = self._create_slip(csrf, **data)
            self.assertIn('alert-danger', response.text, data)
        self.assertFalse(self.production.supplement_ids)

    def test_03_visibility_and_confirm(self):
        """Công đoạn chỉ thấy phiếu mình tạo; nhân viên kho thấy hết và xác nhận được."""
        self.production.action_confirm_stock()
        Slip = self.env['mrp.material.supplement']
        own = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.admin.id, 'reason': 'A',
                           'line_ids': [(0, 0, {'product_id': self.fabric.id, 'quantity': 1})]})
        other = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.worker.id, 'reason': 'B',
                             'line_ids': [(0, 0, {'product_id': self.button.id, 'quantity': 2})]})

        self.authenticate('admin', 'admin')
        listing = self.url_open('/my/material-supplements').text
        self.assertIn(own.name, listing)
        self.assertNotIn(other.name, listing)
        self.assertEqual(self.url_open(f'/my/material-supplements/{other.id}').status_code, 404)
        # Người tạo không phải kho gửi xác nhận thì bị từ chối
        own_page = self.url_open(f'/my/material-supplements/{own.id}').text
        self.assertNotIn(f'/my/material-supplements/{own.id}/confirm', own_page)
        csrf = self._csrf(self.url_open(f'/my/workorders/{self.workorder.id}').text)
        response = self.url_open(f'/my/material-supplements/{own.id}/confirm', data={'csrf_token': csrf})
        self.assertIn('alert-danger', response.text)
        self.assertEqual(own.state, 'draft')

        self.authenticate('sup_stock', 'sup_stock')
        listing = self.url_open('/my/material-supplements').text
        self.assertIn(own.name, listing)
        self.assertIn(other.name, listing)
        page = self.url_open(f'/my/material-supplements/{other.id}').text
        self.assertIn(f'/my/material-supplements/{other.id}/confirm', page)
        self.url_open(f'/my/material-supplements/{other.id}/confirm', data={'csrf_token': self._csrf(page)})
        other.invalidate_recordset()
        self.assertEqual(other.state, 'confirmed')
        self.assertEqual(other.confirm_user_id, self.stock_user)
        self.assertTrue(other.confirm_date)
        self.assertNotIn(f'/my/material-supplements/{other.id}/confirm',
                         self.url_open(f'/my/material-supplements/{other.id}').text)
        self.assertIn(other.name, self.url_open('/my/material-supplements?state=confirmed').text)
        self.assertNotIn(own.name, self.url_open('/my/material-supplements?state=confirmed').text)

    def test_04_model_rules(self):
        """Chỉ nhân viên kho xác nhận; phiếu đã xác nhận không xoá được."""
        slip = self.env['mrp.material.supplement'].with_user(self.worker).sudo().create({
            'workorder_id': self.workorder.id, 'reason': 'C',
            'line_ids': [(0, 0, {'product_id': self.fabric.id, 'quantity': 1})]})
        self.assertEqual(slip.production_id, self.production)
        self.assertEqual(slip.employee_user_id, self.worker)
        self.assertEqual(slip.user_id, self.worker)
        with self.assertRaises(UserError):
            slip.with_user(self.worker).action_confirm()
        self.assertFalse(slip.with_user(self.worker).can_confirm)
        self.assertTrue(slip.with_user(self.stock_user).can_confirm)
        slip.with_user(self.stock_user).action_confirm()
        self.assertEqual(slip.state, 'confirmed')
        with self.assertRaises(UserError):
            slip.with_user(self.stock_user).action_confirm()
        with self.assertRaises(UserError):
            slip.unlink()

    def test_05_cancel(self):
        """Chỉ hủy phiếu nháp: người tạo hoặc NV kho; người khác không hủy được; phiếu đã xác nhận không hủy được."""
        self.production.action_confirm_stock()
        Slip = self.env['mrp.material.supplement']
        own = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.admin.id, 'reason': 'A',
                           'line_ids': [(0, 0, {'product_id': self.fabric.id, 'quantity': 1})]})
        confirmed = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.admin.id, 'reason': 'B',
                                 'line_ids': [(0, 0, {'product_id': self.button.id, 'quantity': 2})]})
        confirmed.with_user(self.stock_user).action_confirm()
        other = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.stock_user.id, 'reason': 'C',
                             'line_ids': [(0, 0, {'product_id': self.button.id, 'quantity': 2})]})

        # Model: người khác không hủy được phiếu nháp không phải của mình
        self.assertFalse(other.with_user(self.worker).can_cancel)
        with self.assertRaises(UserError):
            other.with_user(self.worker).action_cancel()

        self.authenticate('admin', 'admin')
        page = self.url_open(f'/my/material-supplements/{own.id}').text
        self.assertIn(f'/my/material-supplements/{own.id}/cancel', page)
        self.url_open(f'/my/material-supplements/{own.id}/cancel', data={'csrf_token': self._csrf(page)})
        own.invalidate_recordset()
        self.assertEqual(own.state, 'cancel')
        self.assertEqual(own.cancel_user_id, self.admin)
        page = self.url_open(f'/my/material-supplements/{own.id}').text
        self.assertIn('Đã hủy', page)
        self.assertNotIn(f'/my/material-supplements/{own.id}/cancel', page)
        self.assertIn(own.name, self.url_open('/my/material-supplements?state=cancel').text)
        # Phiếu đã xác nhận: người tạo (không phải kho) không hủy được
        page = self.url_open(f'/my/material-supplements/{confirmed.id}').text
        self.assertNotIn(f'/my/material-supplements/{confirmed.id}/cancel', page)
        response = self.url_open(f'/my/material-supplements/{confirmed.id}/cancel',
                                 data={'csrf_token': self._csrf(self.url_open(f'/my/workorders/{self.workorder.id}').text)})
        self.assertIn('alert-danger', response.text)
        confirmed.invalidate_recordset()
        self.assertEqual(confirmed.state, 'confirmed')

        # NV kho: phiếu đã xác nhận cũng không hủy được; phiếu nháp của người khác thì hủy được
        self.authenticate('sup_stock', 'sup_stock')
        self.assertFalse(confirmed.with_user(self.stock_user).can_cancel)
        with self.assertRaises(UserError):
            confirmed.with_user(self.stock_user).action_cancel()
        draft = Slip.create({'workorder_id': self.workorder.id, 'user_id': self.admin.id, 'reason': 'D',
                             'line_ids': [(0, 0, {'product_id': self.fabric.id, 'quantity': 1})]})
        page = self.url_open(f'/my/material-supplements/{draft.id}').text
        self.assertIn(f'/my/material-supplements/{draft.id}/cancel', page)
        self.url_open(f'/my/material-supplements/{draft.id}/cancel', data={'csrf_token': self._csrf(page)})
        draft.invalidate_recordset()
        self.assertEqual(draft.state, 'cancel')
        # Phiếu đã hủy không xác nhận lại được
        self.assertNotIn(f'/my/material-supplements/{own.id}/confirm',
                         self.url_open(f'/my/material-supplements/{own.id}').text)
        with self.assertRaises(UserError):
            own.with_user(self.stock_user).action_confirm()
