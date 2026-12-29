from datetime import date, datetime

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestOvertimeRequest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({
            'name': 'Công ty tăng ca', 'overtime_max_hours_day': 4, 'overtime_max_hours_month': 10})
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Thứ 2 - thứ 6', 'company_id': cls.company.id, 'tz': 'Asia/Ho_Chi_Minh',
            'attendance_ids': [(0, 0, {'name': str(day), 'dayofweek': str(day), 'hour_from': 8, 'hour_to': 17})
                               for day in range(5)]})
        company_vals = {'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)]}
        cls.approver = new_test_user(
            cls.env, login='ot_approver', groups='base.group_user,hr_attendance.group_hr_attendance_officer',
            **company_vals)
        cls.other_officer = new_test_user(
            cls.env, login='ot_other_officer', groups='base.group_user,hr_attendance.group_hr_attendance_officer',
            **company_vals)
        cls.admin = new_test_user(
            cls.env, login='ot_admin', groups='base.group_user,hr_attendance.group_hr_attendance_manager',
            **company_vals)
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Thợ may', 'company_id': cls.company.id, 'attendance_manager_id': cls.approver.id,
            'resource_calendar_id': cls.calendar.id, 'tz': 'Asia/Ho_Chi_Minh', 'date_version': '2020-01-01'})
        # company_id của ngày nghỉ tính theo lịch, không có lịch thì lấy công ty hiện tại: ghi lại sau khi tạo
        holiday = cls.env['resource.calendar.leaves'].create({
            'name': 'Tết Dương lịch', 'calendar_id': False,
            'date_from': datetime(2026, 12, 31, 17, 0), 'date_to': datetime(2027, 1, 1, 16, 59)})
        holiday.company_id = cls.company
        # 04/01/2027 là thứ hai, 09/01/2027 là thứ bảy
        cls.monday = date(2027, 1, 4)

    def _request(self, day=None, hour_from=17.5, hour_to=20.5, **vals):
        return self.env['tiny.overtime.request'].with_company(self.company).create({
            'employee_id': self.employee.id, 'date': day or self.monday, 'hour_from': hour_from, 'hour_to': hour_to,
            'ot_category': 'catch_up', 'description': 'Kịp giao đơn', **vals})

    def test_times_and_type(self):
        request = self._request()
        self.assertTrue(request.name.startswith('OT/2027/'))
        self.assertEqual(request.company_id, self.company)
        self.assertEqual(request.approver_id, self.approver)
        self.assertEqual(request.hours_requested, 3)
        # Giờ Việt Nam UTC+7
        self.assertEqual(request.time_start, datetime(2027, 1, 4, 10, 30))
        self.assertEqual((request.overtime_type_id.code, request.rate), ('OT_NORMAL', 150))
        weekend = self._request(day=date(2027, 1, 9), hour_from=8, hour_to=12)
        self.assertEqual((weekend.overtime_type_id.code, weekend.rate), ('OT_WEEKEND', 200))
        holiday = self._request(day=date(2027, 1, 1), hour_from=8, hour_to=11)
        self.assertEqual((holiday.overtime_type_id.code, holiday.rate), ('OT_HOLIDAY', 300))

    def test_overnight(self):
        request = self._request(hour_from=22, hour_to=1)
        self.assertEqual(request.hours_requested, 3)
        self.assertEqual(request.time_stop, datetime(2027, 1, 4, 18, 0))

    def test_overlap(self):
        self._request()
        with self.assertRaises(ValidationError):
            self._request(hour_from=20, hour_to=21)
        # Phiếu đã hủy không tính trùng
        cancelled = self._request(day=date(2027, 1, 5))
        cancelled.action_cancel()
        self._request(day=date(2027, 1, 5))

    def test_limits(self):
        too_long = self._request(day=date(2027, 1, 8), hour_from=17, hour_to=22)
        with self.assertRaises(UserError):
            too_long.action_submit()
        too_long.action_cancel()
        for day in (4, 5, 6):
            self._request(day=date(2027, 1, day)).action_submit()
        # 9 giờ + 2 giờ vượt trần 10 giờ/tháng
        over_month = self._request(day=date(2027, 1, 7), hour_from=18, hour_to=20)
        with self.assertRaises(UserError):
            over_month.action_submit()
        over_month.action_cancel()
        self._request(day=date(2027, 1, 7), hour_from=18, hour_to=19).action_submit()

    def test_approve_refuse_rights(self):
        request = self._request()
        request.action_submit()
        self.assertEqual(request.state, 'to_approve')
        self.assertTrue(request.activity_ids.filtered(lambda a: a.user_id == self.approver))
        with self.assertRaises(AccessError):
            request.with_user(self.other_officer).action_approve()
        request.with_user(self.approver).action_approve()
        self.assertEqual((request.state, request.hours_approved, request.hours_weighted), ('approved', 3, 4.5))
        self.assertFalse(request.activity_ids)

        refused = self._request(day=date(2027, 1, 5))
        refused.action_submit()
        wizard = self.env['tiny.overtime.refuse.wizard'].with_user(self.approver).create({
            'request_ids': [(6, 0, refused.ids)], 'reason': 'Đủ người'})
        wizard.action_refuse()
        self.assertEqual((refused.state, refused.refuse_reason), ('refused', 'Đủ người'))

    def test_rate_kept_and_payroll_lock(self):
        request = self._request()
        request.action_submit()
        request.hours_approved = 2.5
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.hours_approved, 2.5)
        request.overtime_type_id.rate = 175
        self.assertEqual(request.rate, 150)
        with self.assertRaises(AccessError):
            request.with_user(self.approver).action_close_payroll()
        request.with_user(self.admin).action_close_payroll()
        self.assertEqual(request.state, 'done')
        with self.assertRaises(UserError):
            request.hours_approved = 1
        request.with_user(self.admin).action_reopen_payroll()
        self.assertEqual(request.state, 'approved')

        summary = self.env['tiny.overtime.request']._get_overtime_summary(date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual(summary[self.employee]['OT_NORMAL'], {'hours': 2.5, 'weighted_hours': 3.75, 'rate': 150})
