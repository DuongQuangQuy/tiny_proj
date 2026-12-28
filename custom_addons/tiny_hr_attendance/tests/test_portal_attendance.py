import re
from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

LATITUDE, LONGITUDE = 10.7769, 106.7009


@tagged('post_install', '-at_install')
class TestPortalAttendance(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Công ty điểm danh'})
        cls.worker = cls._user('portal_worker')
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Thợ may portal', 'user_id': cls.worker.id, 'company_id': cls.company.id})
        cls.location = cls.env['tiny.attendance.location'].create({
            'name': 'Xưởng may', 'company_id': cls.company.id,
            'latitude': LATITUDE, 'longitude': LONGITUDE, 'radius': 100, 'max_accuracy': 150})

    @classmethod
    def _user(cls, login):
        # Công ty của nhân viên khác công ty của website
        return new_test_user(cls.env, login=login, password=login, groups='base.group_portal', name=login,
                             company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
                             tz='Asia/Ho_Chi_Minh', lang='en_US')

    def _change(self, action, latitude=LATITUDE, longitude=LONGITUDE, accuracy=10):
        token = re.search(r'csrf_token: "([^"]+)"', self.url_open('/my/attendance').text).group(1)
        res = self.url_open('/my/attendance/change', data={
            'csrf_token': token, 'action': action,
            'latitude': latitude, 'longitude': longitude, 'accuracy': accuracy})
        self.env.invalidate_all()
        return res

    def _attendances(self):
        return self.env['hr.attendance'].search([('employee_id', '=', self.employee.id)])

    def test_distance(self):
        self.assertEqual(self.location._get_distance(LATITUDE, LONGITUDE), 0)
        # 0.001 độ vĩ tuyến khoảng 111 m
        self.assertAlmostEqual(self.location._get_distance(LATITUDE + 0.001, LONGITUDE), 111.2, delta=0.5)
        # Hà Nội - TP.HCM khoảng 1140 km
        self.assertAlmostEqual(self.location._get_distance(21.0285, 105.8542) / 1000, 1143, delta=10)

    def test_location_constraints(self):
        for vals in ({'latitude': 91}, {'longitude': -181}, {'latitude': 0, 'longitude': 0}):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.location.write(vals)

    def test_check_in_then_out(self):
        self.authenticate('portal_worker', 'portal_worker')
        self._change('check_in', latitude=LATITUDE + 0.0005)
        attendance = self._attendances()
        self.assertEqual(len(attendance), 1)
        self.assertFalse(attendance.check_out)
        self.assertEqual(attendance.in_mode, 'portal')
        self.assertEqual(attendance.in_attendance_location_id, self.location)
        self.assertAlmostEqual(attendance.in_distance, 56, delta=1)
        self.assertEqual(attendance.in_accuracy, 10)
        self.assertAlmostEqual(attendance.in_latitude, LATITUDE + 0.0005, places=6)
        # Gửi lại nút vào ca (bấm đúp, tab cũ): không bị đảo thành ra ca
        self.assertIn('alert-danger', self._change('check_in').text)
        self.assertFalse(self._attendances().check_out)
        self._change('check_out')
        attendance = self._attendances()
        self.assertEqual(len(attendance), 1)
        self.assertTrue(attendance.check_out)
        self.assertEqual(attendance.out_mode, 'portal')
        self.assertEqual(attendance.out_attendance_location_id, self.location)

    def test_refused_positions(self):
        self.authenticate('portal_worker', 'portal_worker')
        for vals in (
            {'latitude': LATITUDE + 0.001},  # 111 m, bán kính 100 m
            {'accuracy': 151},
            {'latitude': ''}, {'latitude': 'nan'}, {'longitude': '200'}, {'accuracy': '-1'}, {'accuracy': 'inf'},
        ):
            with self.subTest(vals):
                self.assertIn('alert-danger', self._change('check_in', **vals).text)
                self.assertFalse(self._attendances())
        self.location.max_accuracy = 0
        self._change('check_in', accuracy=5000)
        self.assertTrue(self._attendances())
        # Ra ca cũng phải đúng vị trí
        self.assertIn('alert-danger', self._change('check_out', latitude=LATITUDE + 0.001).text)
        self.assertFalse(self._attendances().check_out)

    def test_location_company(self):
        """Vị trí của công ty khác không dùng được, vị trí không chọn công ty thì dùng chung."""
        self.authenticate('portal_worker', 'portal_worker')
        self.location.company_id = self.env.ref('base.main_company')
        self.assertIn('alert-danger', self._change('check_in').text)
        self.assertNotIn('o_attendance_form', self.url_open('/my/attendance').text)
        self.location.company_id = False
        self._change('check_in')
        self.assertTrue(self._attendances())

    def test_user_without_employee(self):
        other = self._user('portal_no_employee')
        self.authenticate(other.login, other.login)
        page = self.url_open('/my/attendance')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('o_attendance_form', page.text)
        self.assertNotIn('href="/my/attendance"', page.text)
        self.assertNotIn('/my/attendance', self.url_open('/my/home').text)
        self.assertEqual(self._change('check_in').status_code, 404)
        self.authenticate('portal_worker', 'portal_worker')
        self.assertIn('href="/my/attendance"', self.url_open('/my/security').text)  # menu website
        # Trang /my có thêm thẻ điểm danh ngoài menu
        self.assertGreater(self.url_open('/my/home').text.count('href="/my/attendance"'),
                           self.url_open('/my/security').text.count('href="/my/attendance"'))

    def test_core_route_does_not_bypass_gps(self):
        """Route chấm công trên thanh công cụ backend của core không kiểm tra GPS, chỉ dành cho người dùng nội bộ."""
        company = self.env.ref('base.main_company')
        for login, group, allowed in (('att_portal', 'base.group_portal', False), ('att_user', 'base.group_user', True)):
            user = new_test_user(self.env, login=login, password=login, groups=group, company_id=company.id)
            employee = self.env['hr.employee'].create({'name': login, 'user_id': user.id, 'company_id': company.id})
            self.authenticate(login, login)
            res = self.url_open('/hr_attendance/systray_check_in_out', json={'params': {}})
            self.assertEqual('error' not in res.json(), allowed)
            self.env.invalidate_all()
            self.assertEqual(bool(employee.attendance_ids), allowed)

    def test_history_timezone_and_owner(self):
        other = self.env['hr.employee'].create({'name': 'Người khác', 'company_id': self.company.id})
        start = fields.Datetime.to_datetime('2026-03-02 01:00:00')
        self.env['hr.attendance'].create([
            {'employee_id': self.employee.id, 'check_in': start, 'check_out': start + timedelta(hours=2)},
            {'employee_id': other.id, 'check_in': start + timedelta(days=1), 'check_out': start + timedelta(days=1, hours=2)},
        ])
        self.authenticate('portal_worker', 'portal_worker')
        page = self.url_open('/my/attendance').text
        self.assertIn('02/03/2026 08:00', page)
        self.assertIn('02:00', page)
        self.assertNotIn('03/03/2026', page)

    def test_portal_tour(self):
        self.start_tour('/my/attendance', 'tiny_portal_attendance', login='portal_worker')
        self.env.invalidate_all()
        attendance = self._attendances()
        self.assertEqual((attendance.in_mode, attendance.out_mode), ('portal', 'portal'))
        self.assertTrue(attendance.check_out)

    def test_location_form_tour(self):
        action = self.env.ref('tiny_hr_attendance.tiny_attendance_location_action')
        self.start_tour('/odoo/action-%d/new' % action.id, 'tiny_attendance_location_form', login='admin')
        location = self.env['tiny.attendance.location'].search([('name', '=', 'Xưởng tour')])
        self.assertAlmostEqual(location.latitude, 10.5)
        self.assertAlmostEqual(location.longitude, 106.25)
