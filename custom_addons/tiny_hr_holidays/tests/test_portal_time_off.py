import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
       b'\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82')


@tagged('post_install', '-at_install')
class TestPortalTimeOff(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Công ty nghỉ phép'})
        cls.approver = new_test_user(
            cls.env, login='time_off_approver', groups='base.group_user',
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])
        cls.worker = cls._user('portal_worker')
        cls.employee = cls._employee('Thợ may portal', cls.worker)
        cls.day_type = cls._type('Phép năm', requires_allocation=True, leave_validation_type='manager')
        cls.half_type = cls._type('Tour nửa ngày', request_unit='half_day', support_document=True)
        cls.hour_type = cls._type('Tour giờ', request_unit='hour')
        today = fields.Date.today()
        cls.monday = today + timedelta(days=14 - today.weekday())
        cls.allocation = cls.env['hr.leave.allocation'].create({
            'name': 'Cấp phép', 'employee_id': cls.employee.id, 'holiday_status_id': cls.day_type.id,
            'number_of_days': 3, 'date_from': today - timedelta(days=60), 'date_to': today + timedelta(days=200)})
        cls.allocation.action_approve()

    @classmethod
    def _user(cls, login):
        # Công ty của nhân viên khác công ty của website
        return new_test_user(cls.env, login=login, password=login, groups='base.group_portal', name=login,
                             company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
                             tz='Asia/Ho_Chi_Minh', lang='en_US')

    @classmethod
    def _employee(cls, name, user):
        return cls.env['hr.employee'].create({
            'name': name, 'user_id': user.id, 'company_id': cls.company.id, 'leave_manager_id': cls.approver.id,
            'tz': 'Asia/Ho_Chi_Minh', 'date_version': '2020-01-01'})

    @classmethod
    def _type(cls, name, **vals):
        return cls.env['hr.leave.type'].create({
            'name': name, 'company_id': cls.company.id, 'requires_allocation': False, 'request_unit': 'day', **vals})

    def setUp(self):
        super().setUp()
        self.authenticate('portal_worker', 'portal_worker')

    def _post(self, url, data, files=None):
        token = re.search(r'csrf_token: "([^"]+)"', self.url_open('/my/security').text).group(1)
        res = self.url_open(url, data={'csrf_token': token, **data}, files=files)
        self.env.invalidate_all()
        return res

    def _request(self, leave_type=None, date_from=None, date_to=None, files=None, **data):
        date_from = date_from or self.monday
        return self._post('/my/time-off/new', {
            'holiday_status_id': (leave_type or self.day_type).id, 'request_date_from': date_from,
            'request_date_to': date_to or date_from, 'name': 'Việc gia đình', **data}, files=files)

    def _leaves(self):
        return self.env['hr.leave'].search([('employee_id', '=', self.employee.id)])

    def _assert_refused(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertIn('alert-danger', response.text)

    def test_request_approve_cancel(self):
        res = self._request(date_to=self.monday + timedelta(days=1))
        self.assertIn('alert-success', res.text)
        leave = self._leaves()
        self.assertEqual((leave.state, leave.number_of_days, leave.private_name), ('confirm', 2, 'Việc gia đình'))
        self.assertEqual(leave.company_id, self.company)
        self.assertEqual(leave.create_uid, self.worker)
        # Người duyệt nhận việc cần làm, số phép còn lại đã trừ đơn chờ duyệt
        self.assertEqual(leave.activity_ids.user_id, self.approver)
        page = self.url_open('/my/time-off').text
        self.assertIn('1 days', page)
        self.assertIn('/my/time-off/%d"' % leave.id, page)
        leave.with_user(self.approver).action_approve()
        self.assertEqual(leave.state, 'validate')
        self.assertIn('badge text-bg-success', self.url_open('/my/time-off/%d' % leave.id).text)
        self._assert_refused(self._post('/my/time-off/%d/cancel' % leave.id, {'reason': ' '}))
        self.assertEqual(leave.state, 'validate')
        self._post('/my/time-off/%d/cancel' % leave.id, {'reason': 'Đổi kế hoạch'})
        self.assertEqual(leave.state, 'cancel')
        self.assertFalse(self.env['resource.calendar.leaves'].search([('holiday_id', '=', leave.id)]))
        self.assertIn('Đổi kế hoạch', ' '.join(leave.message_ids.mapped('body')))
        # Còn 3 trên tổng 3
        self.assertEqual(self.url_open('/my/time-off').text.count('3 days'), 2)

    def test_cancel_not_allowed(self):
        self._request()
        leave = self._leaves()
        leave.action_refuse()
        self._assert_refused(self._post('/my/time-off/%d/cancel' % leave.id, {'reason': 'x'}))
        self.assertEqual(leave.state, 'refuse')
        past = self.env['hr.leave'].create({
            'employee_id': self.employee.id, 'holiday_status_id': self.day_type.id,
            'request_date_from': self.monday - timedelta(days=21), 'request_date_to': self.monday - timedelta(days=21)})
        self._assert_refused(self._post('/my/time-off/%d/cancel' % past.id, {'reason': 'x'}))
        self.assertEqual(past.state, 'confirm')

    def test_refused_requests(self):
        other_company_type = self._type('Khác công ty', company_id=self.env.ref('base.main_company').id)
        no_allocation = self._type('Chưa cấp phép', requires_allocation=True)
        for vals in (
            {'date_to': self.monday + timedelta(days=3)},  # 4 ngày, chỉ có 3 ngày phép
            {'date_to': self.monday - timedelta(days=1)},
            {'date_from': self.monday + timedelta(days=5)},  # thứ bảy
            {'date_from': 'abc'}, {'date_from': '2026-02-31'}, {'date_from': '0001-01-01', 'date_to': self.monday},
            {'date_to': '9999-12-31'},
            {'name': ' '}, {'holiday_status_id': ''},
            {'leave_type': other_company_type}, {'leave_type': no_allocation},
            {'leave_type': self.half_type, 'request_date_from_period': 'pm', 'request_date_to_period': 'am'},
            {'leave_type': self.half_type},
            {'leave_type': self.hour_type, 'request_hour_from': '10:00', 'request_hour_to': '09:00'},
            {'leave_type': self.hour_type, 'request_hour_from': '25:00', 'request_hour_to': ''},
        ):
            with self.subTest(vals):
                self._assert_refused(self._request(**vals))
                self.assertFalse(self._leaves())
        form = self.url_open('/my/time-off/new').text
        self.assertIn('Phép năm', form)
        self.assertNotIn('Khác công ty', form)
        self.assertNotIn('Chưa cấp phép', form)

    def test_overlap(self):
        self._request()
        for state in ('confirm', 'validate'):
            if state == 'validate':
                self._leaves().action_approve()
            res = self._request()
            self._assert_refused(res)
            self.assertIn('already booked time off', res.text)
            self.assertEqual(self._leaves().state, state)

    def test_mandatory_day(self):
        self.env['hr.leave.mandatory.day'].create({
            'name': 'Giao hàng gấp', 'company_id': self.company.id,
            'start_date': self.monday, 'end_date': self.monday})
        self._assert_refused(self._request())
        self.assertFalse(self._leaves())

    def test_extra_values_ignored(self):
        """Không tự duyệt hoặc tạo đơn cho người khác bằng cách gửi thêm trường."""
        other = self._employee('Người khác', self._user('portal_other'))
        self._request(state='validate', employee_id=other.id, number_of_days=0)
        self.assertEqual(self._leaves().state, 'confirm')
        self.assertFalse(self.env['hr.leave'].search([('employee_id', '=', other.id)]))

    def test_half_day_and_hours(self):
        self._request(self.half_type, request_date_from_period='pm', request_date_to_period='pm')
        leave = self._leaves()
        self.assertEqual(leave.number_of_days, 0.5)
        self.assertIn('(afternoon)', self.url_open('/my/time-off').text)
        self._request(self.hour_type, date_from=self.monday + timedelta(days=1),
                      request_hour_from='08:30', request_hour_to='10:00')
        leave = self._leaves() - leave
        self.assertEqual(leave.number_of_hours, 1.5)
        # 08:30 giờ Việt Nam
        self.assertEqual(leave.date_from.strftime('%H:%M'), '01:30')
        self.assertIn('01:30 hours', self.url_open('/my/time-off/%d' % leave.id).text)

    def test_no_validation(self):
        self.day_type.leave_validation_type = 'no_validation'
        self._request()
        self.assertEqual(self._leaves().state, 'validate')

    def test_attachments_and_owner(self):
        half = {'request_date_from_period': 'am', 'request_date_to_period': 'pm'}
        for name, content in (('x.png', b'<html><script>1</script></html>'),
                              ('x.svg', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')):
            self._assert_refused(self._request(self.half_type, files={'attachments': (name, content, 'image/png')}, **half))
        self.assertFalse(self._leaves())
        self._request(self.half_type, files={'attachments': ('giay.png', PNG, 'image/png')}, **half)
        leave = self._leaves()
        attachment = leave.attachment_ids
        self.assertEqual(attachment.name, 'giay.png')
        url = '/my/time-off/%d/attachments/%d' % (leave.id, attachment.id)
        self.assertEqual(self.url_open(url).content, attachment.raw)
        stranger = self.env['ir.attachment'].create({'name': 'mật', 'raw': b'x'})
        self.assertEqual(self.url_open('/my/time-off/%d/attachments/%d' % (leave.id, stranger.id)).status_code, 404)
        self._employee('Người khác', self._user('portal_other'))
        self.authenticate('portal_other', 'portal_other')
        self.assertEqual(self.url_open(url).status_code, 404)
        self.assertEqual(self.url_open('/my/time-off/%d' % leave.id).status_code, 404)
        self.assertEqual(self._post('/my/time-off/%d/cancel' % leave.id, {'reason': 'x'}).status_code, 404)
        self.assertEqual(leave.state, 'confirm')

    def test_user_without_employee(self):
        link = 'href="/my/time-off"'
        menus = self.url_open('/my/security').text.count(link)  # menu website
        self.assertTrue(menus)
        self.assertEqual(self.url_open('/my/home').text.count(link), menus + 1)  # thêm thẻ trên /my
        self._user('portal_no_employee')
        self.authenticate('portal_no_employee', 'portal_no_employee')
        page = self.url_open('/my/time-off')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('/my/time-off/new', page.text)
        self.assertNotIn('/my/time-off', self.url_open('/my/home').text)
        self.assertEqual(self.url_open('/my/time-off/new').status_code, 404)

    def test_pager(self):
        self.env['hr.leave'].with_context(leave_skip_date_check=True).create([{
            'employee_id': self.employee.id, 'holiday_status_id': self.half_type.id,
            'request_date_from': self.monday + timedelta(weeks=week), 'request_date_to': self.monday + timedelta(weeks=week),
        } for week in range(21)])
        page = self.url_open('/my/time-off/page/2')
        self.assertEqual(page.status_code, 200)
        self.assertIn(self.monday.strftime('%d/%m/%Y'), page.text)
        self.assertNotIn(self.monday.strftime('%d/%m/%Y'), self.url_open('/my/time-off').text)

    def test_portal_tour(self):
        self.start_tour('/my/time-off', 'tiny_portal_time_off', login='portal_worker')
        self.env.invalidate_all()
        leave = self._leaves()
        self.assertEqual((leave.state, leave.number_of_days), ('cancel', 0.5))
