import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPortalOvertime(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Công ty tăng ca portal', 'overtime_request_days_after': 3})
        company_vals = {'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)]}
        cls.approver = new_test_user(
            cls.env, login='ot_portal_approver', groups='base.group_user,hr_attendance.group_hr_attendance_officer',
            **company_vals)
        # Công ty của nhân viên khác công ty của website
        cls.worker = new_test_user(
            cls.env, login='ot_worker', password='ot_worker', groups='base.group_portal', name='ot_worker',
            tz='Asia/Ho_Chi_Minh', lang='en_US', **company_vals)
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Thợ in portal', 'user_id': cls.worker.id, 'company_id': cls.company.id,
            'attendance_manager_id': cls.approver.id, 'tz': 'Asia/Ho_Chi_Minh', 'date_version': '2020-01-01'})
        cls.other_worker = new_test_user(
            cls.env, login='ot_other_worker', groups='base.group_portal', **company_vals)
        cls.other_employee = cls.env['hr.employee'].create({
            'name': 'Thợ khác', 'user_id': cls.other_worker.id, 'company_id': cls.company.id,
            'date_version': '2020-01-01'})
        cls.today = fields.Date.today()

    def setUp(self):
        super().setUp()
        self.authenticate('ot_worker', 'ot_worker')

    def _post(self, url, data):
        token = re.search(r'csrf_token: "([^"]+)"', self.url_open('/my/security').text).group(1)
        res = self.url_open(url, data={'csrf_token': token, **data})
        self.env.invalidate_all()
        return res

    def _request(self, day=None, **data):
        return self._post('/my/overtime/new', {
            'date': day or self.today, 'hour_from': '17:30', 'hour_to': '20:00', 'ot_category': 'workshop_request',
            'description': 'Chạy thêm đơn in', **data})

    def _overtimes(self):
        return self.env['tiny.overtime.request'].search([('employee_id', '=', self.employee.id)])

    def test_request_and_cancel(self):
        res = self.url_open('/my/overtime')
        self.assertEqual(res.status_code, 200)
        self.assertIn('/my/overtime/new', res.text)
        # Ô giờ gõ tay dạng 24 giờ, không phụ thuộc AM/PM của trình duyệt
        res = self.url_open('/my/overtime/new')
        self.assertIn('placeholder="18:20"', res.text)

        res = self._request()
        self.assertIn('alert-success', res.text)
        overtime = self._overtimes()
        self.assertEqual(
            (overtime.state, overtime.source, overtime.hours_requested, overtime.ot_category, overtime.company_id),
            ('to_approve', 'portal', 2.5, 'workshop_request', self.company))
        self.assertEqual(overtime.create_uid, self.worker)
        self.assertTrue(overtime.activity_ids.filtered(lambda a: a.user_id == self.approver))

        # Trùng giờ thì báo lỗi trên form, không tạo phiếu
        res = self._request(hour_from='19:00', hour_to='21:00')
        self.assertIn('alert-danger', res.text)
        self.assertEqual(len(self._overtimes()), 1)

        # Hủy cần lý do
        res = self._post('/my/overtime/%d/cancel' % overtime.id, {'reason': ''})
        self.assertIn('alert-danger', res.text)
        self._post('/my/overtime/%d/cancel' % overtime.id, {'reason': 'Không cần làm nữa'})
        self.assertEqual((overtime.state, overtime.cancel_reason), ('cancel', 'Không cần làm nữa'))
        self.assertFalse(overtime.activity_ids)

    def test_validation(self):
        res = self._request(day=self.today - timedelta(days=10))
        self.assertIn('alert-danger', res.text)
        res = self._request(ot_category='other')
        self.assertIn('alert-danger', res.text)
        res = self._request(description=' ')
        self.assertIn('alert-danger', res.text)
        res = self._request(hour_from='25:00')
        self.assertIn('alert-danger', res.text)
        self.assertFalse(self._overtimes())

    def test_hour_formats(self):
        self._request(hour_from='18h20', hour_to='2200')
        overtime = self._overtimes()
        self.assertEqual((round(overtime.hour_from, 4), overtime.hour_to), (round(18 + 20 / 60, 4), 22))

    def test_other_employee_request_hidden(self):
        other = self.env['tiny.overtime.request'].create({
            'employee_id': self.other_employee.id, 'date': self.today, 'hour_from': 18, 'hour_to': 20,
            'ot_category': 'catch_up', 'description': 'Việc khác'})
        self.assertEqual(self.url_open('/my/overtime/%d' % other.id).status_code, 404)
        self.assertEqual(self._post('/my/overtime/%d/cancel' % other.id, {'reason': 'x'}).status_code, 404)
