import math

import pytz

from odoo import http, _
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import format_duration
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager

_ITEMS_PER_PAGE = 30


class AttendancePortal(CustomerPortal):

    def _attendance_page_values(self, employee, page=1, **extra):
        tz = pytz.timezone(request.env.user.tz or employee._get_tz())

        def fmt_dt(dt, fmt='%d/%m/%Y %H:%M'):
            return pytz.utc.localize(dt).astimezone(tz).strftime(fmt) if dt else '—'

        Attendance = request.env['hr.attendance'].sudo()
        domain = [('employee_id', '=', employee.id)]
        pager = portal_pager(
            url='/my/attendance', total=Attendance.search_count(domain) if employee else 0,
            page=int(page) if str(page).isdigit() else 1, step=_ITEMS_PER_PAGE)
        return {
            'employee': employee,
            'is_checked_in': employee.attendance_state == 'checked_in',
            'last_attendance': employee.last_attendance_id,
            'locations': employee._get_attendance_locations() if employee else [],
            'attendances': Attendance.search(
                domain, limit=_ITEMS_PER_PAGE, offset=pager['offset']) if employee else Attendance,
            'pager': pager,
            'fmt_dt': fmt_dt,
            'fmt_hours': format_duration,
            'page_name': 'attendance',
            **extra,
        }

    @http.route('/my/attendance', auth='user', website=True, type='http')
    def portal_attendance(self, page=1, done=None, **kw):
        employee = request.env.user._get_portal_attendance_employee()
        return request.render('tiny_hr_attendance.portal_my_attendance', self._attendance_page_values(
            employee, page=page, done=done if done in ('check_in', 'check_out') else None))

    def _parse_position(self, latitude, longitude, accuracy):
        """Tọa độ do trình duyệt gửi lên. Thiếu hoặc sai thì coi như không có GPS."""
        try:
            latitude, longitude, accuracy = float(latitude), float(longitude), float(accuracy)
        except (TypeError, ValueError):
            latitude = longitude = accuracy = math.nan
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and 0 <= accuracy < math.inf):
            raise UserError(_("Your position could not be read. Please allow location access and try again."))
        return latitude, longitude, accuracy

    @http.route('/my/attendance/change', auth='user', website=True, type='http', methods=['POST'])
    def portal_attendance_change(self, action=None, latitude=None, longitude=None, accuracy=None, **kw):
        employee = request.env.user._get_portal_attendance_employee()
        if not employee:
            raise request.not_found()
        device_info = {}
        if employee.company_id.attendance_device_tracking:
            device_info = {
                'ip_address': request.geoip.ip,
                'browser': request.httprequest.user_agent.browser,
            }
        try:
            with request.env.cr.savepoint():
                employee._portal_attendance_change(
                    action, *self._parse_position(latitude, longitude, accuracy), device_info=device_info)
        except UserError as e:
            return request.render('tiny_hr_attendance.portal_my_attendance', self._attendance_page_values(
                employee, error=e.args[0] if e.args else str(e)))
        return request.redirect('/my/attendance?done=%s' % action)
