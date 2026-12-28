from dateutil.relativedelta import relativedelta

from odoo import fields, http, _
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import format_duration
from odoo.tools.mimetypes import guess_mimetype
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager

_ITEMS_PER_PAGE = 20
_MAX_FILE_SIZE = 20 * 1024 * 1024


class TimeOffPortal(CustomerPortal):

    def _get_portal_time_off(self, leave_id):
        """Đơn nghỉ (sudo) của chính người đang đăng nhập, không có thì trả về rỗng."""
        employee = request.env.user._get_portal_time_off_employee()
        return employee.env['hr.leave'].search([('id', '=', leave_id), ('employee_id', '=', employee.id)])

    def _time_off_format_values(self):
        def fmt_date(date):
            return date.strftime('%d/%m/%Y')

        def fmt_amount(amount, unit):
            return _("%s hours", format_duration(amount)) if unit == 'hour' else _("%g days", amount)

        def fmt_period(leave):
            date_from, date_to = fmt_date(leave.request_date_from), fmt_date(leave.request_date_to)
            if leave.request_unit_hours:
                date_from = '%s %s' % (date_from, format_duration(leave.request_hour_from))
                date_to = '%s %s' % (date_to, format_duration(leave.request_hour_to))
            elif leave.request_unit_half:
                periods = {'am': _("morning"), 'pm': _("afternoon")}
                period_from = periods.get(leave.request_date_from_period)
                period_to = periods.get(leave.request_date_to_period)
                if date_from == date_to:
                    return '%s (%s)' % (date_from, period_from) if period_from == period_to else date_from
                date_from, date_to = '%s (%s)' % (date_from, period_from), '%s (%s)' % (date_to, period_to)
            return date_from if date_from == date_to else '%s - %s' % (date_from, date_to)

        def fmt_leave_duration(leave):
            unit = leave.leave_type_request_unit
            return fmt_amount(leave.number_of_hours if unit == 'hour' else leave.number_of_days, unit)

        return {
            'fmt_date': fmt_date,
            'fmt_amount': fmt_amount,
            'fmt_period': fmt_period,
            'fmt_leave_duration': fmt_leave_duration,
        }

    @http.route(['/my/time-off', '/my/time-off/page/<int:page>'], auth='user', website=True, type='http')
    def portal_time_off(self, page=1, **kw):
        employee = request.env.user._get_portal_time_off_employee()
        Leave = employee.env['hr.leave']
        domain = [('employee_id', '=', employee.id)]
        pager = portal_pager(
            url='/my/time-off', total=Leave.search_count(domain) if employee else 0, page=page, step=_ITEMS_PER_PAGE)
        return request.render('tiny_hr_holidays.portal_my_time_off', {
            **self._time_off_format_values(),
            'employee': employee,
            'balances': employee._get_portal_leave_balances() if employee else [],
            'leaves': Leave.search(domain, order='request_date_from desc, id desc', limit=_ITEMS_PER_PAGE,
                                   offset=pager['offset']) if employee else Leave,
            'pager': pager,
            'page_name': 'time_off',
        })

    def _parse_time_off_hour(self, value):
        try:
            hour, minute = (int(part) for part in value.split(':')[:2])
        except (AttributeError, ValueError):
            hour = minute = -1
        if not (0 <= hour < 24 and 0 <= minute < 60):
            raise UserError(_("Please enter the start time and the end time."))
        return hour + minute / 60

    def _parse_time_off_vals(self, employee, post):
        """Đổi dữ liệu form thành giá trị của hr.leave, chỉ nhận các trường cho phép."""
        leave_type = employee._get_portal_leave_types().filtered(
            lambda t: str(t.id) == post.get('holiday_status_id'))
        if not leave_type:
            raise UserError(_("Please select a time off type."))
        unit = leave_type.request_unit
        try:
            date_from = fields.Date.to_date(post.get('request_date_from'))
            # Nghỉ theo giờ chỉ trong một ngày
            date_to = date_from if unit == 'hour' else fields.Date.to_date(post.get('request_date_to'))
        except ValueError:
            date_from = date_to = None
        if not date_from or not date_to:
            raise UserError(_("Please enter the start date and the end date."))
        if date_from > date_to:
            raise UserError(_("The start date must be before or equal to the end date."))
        today = fields.Date.today()
        if date_from < today - relativedelta(years=1) or date_to > today + relativedelta(years=1):
            raise UserError(_("Please choose dates within one year from today."))
        reason = (post.get('name') or '').strip()
        if not reason:
            raise UserError(_("Please enter the reason for your time off."))
        vals = {
            'holiday_status_id': leave_type.id,
            'request_date_from': date_from,
            'request_date_to': date_to,
            'name': reason,
        }
        if unit == 'half_day':
            period_from, period_to = post.get('request_date_from_period'), post.get('request_date_to_period')
            if period_from not in ('am', 'pm') or period_to not in ('am', 'pm'):
                raise UserError(_("Please select morning or afternoon."))
            if date_from == date_to and (period_from, period_to) == ('pm', 'am'):
                raise UserError(_("The time off cannot start in the afternoon and end in the morning of the same day."))
            vals.update(request_date_from_period=period_from, request_date_to_period=period_to)
        elif unit == 'hour':
            hour_from = self._parse_time_off_hour(post.get('request_hour_from'))
            hour_to = self._parse_time_off_hour(post.get('request_hour_to'))
            if hour_from >= hour_to:
                raise UserError(_("The end time must be after the start time."))
            vals.update(request_hour_from=hour_from, request_hour_to=hour_to)
        return vals

    def _parse_time_off_attachments(self):
        attachments = []
        for file in request.httprequest.files.getlist('attachments'):
            if not file.filename:
                continue
            data = file.read(_MAX_FILE_SIZE + 1)
            if len(data) > _MAX_FILE_SIZE:
                raise UserError(_('File "%s" is larger than 20MB.', file.filename))
            # Theo nội dung file, không theo loại do trình duyệt khai
            mimetype = guess_mimetype(data, default='')
            if mimetype != 'application/pdf' and (not mimetype.startswith('image/') or 'svg' in mimetype):
                raise UserError(_('File "%s" is not an image or a PDF.', file.filename))
            attachments.append({'name': file.filename, 'raw': data})
        return attachments

    @http.route('/my/time-off/new', auth='user', website=True, type='http', methods=['GET', 'POST'])
    def portal_time_off_new(self, **post):
        employee = request.env.user._get_portal_time_off_employee()
        if not employee:
            raise request.not_found()
        error = None
        if request.httprequest.method == 'POST':
            try:
                with request.env.cr.savepoint():
                    leave = employee._portal_request_time_off(
                        self._parse_time_off_vals(employee, post), self._parse_time_off_attachments())
                return request.redirect('/my/time-off/%d?done=request' % leave.id)
            except UserError as e:
                error = e.args[0] if e.args else str(e)
        return request.render('tiny_hr_holidays.portal_time_off_form', {
            **self._time_off_format_values(),
            'employee': employee,
            'leave_types': employee._get_portal_leave_types(),
            'balances': employee._get_portal_leave_balances(),
            'post': post,
            'error': error,
            'page_name': 'time_off_form',
        })

    def _render_time_off(self, leave, **extra):
        return request.render('tiny_hr_holidays.portal_time_off_detail', {
            **self._time_off_format_values(),
            'leave': leave,
            'page_name': 'time_off_detail',
            **extra,
        })

    @http.route('/my/time-off/<int:leave_id>', auth='user', website=True, type='http')
    def portal_time_off_detail(self, leave_id, done=None, **kw):
        leave = self._get_portal_time_off(leave_id)
        if not leave:
            raise request.not_found()
        return self._render_time_off(leave, done=done)

    @http.route('/my/time-off/<int:leave_id>/cancel', auth='user', website=True, type='http', methods=['POST'])
    def portal_time_off_cancel(self, leave_id, reason=None, **kw):
        leave = self._get_portal_time_off(leave_id)
        if not leave:
            raise request.not_found()
        try:
            with request.env.cr.savepoint():
                leave._portal_cancel(reason)
        except UserError as e:
            return self._render_time_off(leave, error=e.args[0] if e.args else str(e))
        return request.redirect('/my/time-off/%d?done=cancel' % leave.id)

    @http.route('/my/time-off/<int:leave_id>/attachments/<int:attachment_id>', auth='user', website=True, type='http')
    def portal_time_off_attachment(self, leave_id, attachment_id, **kw):
        attachment = self._get_portal_time_off(leave_id).attachment_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment:
            raise request.not_found()
        return request.env['ir.binary']._get_stream_from(attachment).get_response(as_attachment=True)
