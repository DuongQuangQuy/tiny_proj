from dateutil.relativedelta import relativedelta

from odoo import fields, http, _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import format_duration
from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager

_ITEMS_PER_PAGE = 20
# Đăng ký trước tối đa bao nhiêu ngày
_MAX_DAYS_AHEAD = 31


class OvertimePortal(CustomerPortal):

    def _get_portal_overtime(self, overtime_id):
        """Phiếu tăng ca (sudo) của chính người đang đăng nhập, không có thì trả về rỗng."""
        employee = request.env.user._get_portal_overtime_employee()
        return employee.env['tiny.overtime.request'].search([
            ('id', '=', overtime_id), ('employee_id', '=', employee.id)])

    def _overtime_format_values(self):
        def fmt_date(date):
            return date.strftime('%d/%m/%Y')

        def fmt_hours(hours):
            return _("%s hours", format_duration(hours))

        def fmt_period(overtime):
            return '%s - %s' % (format_duration(overtime.hour_from), format_duration(overtime.hour_to))

        return {
            'fmt_date': fmt_date,
            'fmt_hours': fmt_hours,
            'fmt_period': fmt_period,
            'fmt_time': format_duration,
        }

    def _overtime_month_summary(self, employee):
        """Giờ đã duyệt và giờ chờ duyệt trong tháng này."""
        today = fields.Date.context_today(employee.with_context(tz=employee.tz))
        groups = employee.env['tiny.overtime.request']._read_group([
            ('employee_id', '=', employee.id),
            ('date', '>=', today.replace(day=1)),
            ('date', '<=', today + relativedelta(day=31)),
            ('state', 'in', ('to_approve', 'approved', 'done')),
        ], ['state'], ['hours_requested:sum', 'hours_approved:sum'])
        summary = {'month': today.strftime('%m/%Y'), 'approved': 0.0, 'to_approve': 0.0}
        for state, requested, approved in groups:
            if state == 'to_approve':
                summary['to_approve'] += requested
            else:
                summary['approved'] += approved
        return summary

    @http.route(['/my/overtime', '/my/overtime/page/<int:page>'], auth='user', website=True, type='http')
    def portal_overtime(self, page=1, **kw):
        employee = request.env.user._get_portal_overtime_employee()
        Overtime = employee.env['tiny.overtime.request']
        domain = [('employee_id', '=', employee.id)]
        pager = portal_pager(
            url='/my/overtime', total=Overtime.search_count(domain) if employee else 0, page=page,
            step=_ITEMS_PER_PAGE)
        return request.render('tiny_hr_overtime.portal_my_overtime', {
            **self._overtime_format_values(),
            'employee': employee,
            'summary': self._overtime_month_summary(employee) if employee else {},
            'overtimes': Overtime.search(domain, limit=_ITEMS_PER_PAGE, offset=pager['offset'])
            if employee else Overtime,
            'pager': pager,
            'page_name': 'overtime',
        })

    def _parse_overtime_hour(self, value, label):
        try:
            hour, minute = (int(part) for part in value.split(':')[:2])
        except (AttributeError, ValueError):
            hour = minute = -1
        if not (0 <= hour < 24 and 0 <= minute < 60):
            raise UserError(_("Please enter the %s.", label))
        return hour + minute / 60

    def _get_post_time(self, post, name):
        """Giờ dạng HH:MM: form chọn giờ (00-23) và phút riêng, hoặc một ô HH:MM."""
        if post.get('%s_hour' % name):
            return '%s:%s' % (post['%s_hour' % name], post.get('%s_minute' % name) or '00')
        return post.get(name)

    def _parse_overtime_vals(self, employee, post):
        """Đổi dữ liệu form thành giá trị của tiny.overtime.request, chỉ nhận các trường cho phép."""
        try:
            date = fields.Date.to_date(post.get('date'))
        except ValueError:
            date = None
        if not date:
            raise UserError(_("Please enter the overtime date."))
        today = fields.Date.context_today(employee.with_context(tz=employee.tz))
        days_after = employee.company_id.overtime_request_days_after
        if date < today - relativedelta(days=days_after):
            raise UserError(_(
                "Overtime must be requested at the latest %s days after the overtime date. "
                "Please contact your manager.", days_after))
        if date > today + relativedelta(days=_MAX_DAYS_AHEAD):
            raise UserError(_("Overtime can be requested at most %s days in advance.", _MAX_DAYS_AHEAD))
        hour_from = self._parse_overtime_hour(self._get_post_time(post, 'hour_from'), _("start time"))
        hour_to = self._parse_overtime_hour(self._get_post_time(post, 'hour_to'), _("end time"))
        category = post.get('ot_category')
        if category not in dict(employee.env['tiny.overtime.request']._fields['ot_category'].selection):
            raise UserError(_("Please choose the overtime category."))
        description = (post.get('description') or '').strip()
        if not description:
            raise UserError(_("Please enter the reason for the overtime."))
        return {
            'date': date,
            'hour_from': hour_from,
            'hour_to': hour_to,
            'ot_category': category,
            'description': description,
        }

    @http.route('/my/overtime/new', auth='user', website=True, type='http', methods=['GET', 'POST'])
    def portal_overtime_new(self, **post):
        employee = request.env.user._get_portal_overtime_employee()
        if not employee:
            raise request.not_found()
        error = None
        if request.httprequest.method == 'POST':
            try:
                with request.env.cr.savepoint():
                    overtime = employee._portal_request_overtime(self._parse_overtime_vals(employee, post))
                return request.redirect('/my/overtime/%d?done=request' % overtime.id)
            except (UserError, ValidationError) as e:
                error = e.args[0] if e.args else str(e)
        return request.render('tiny_hr_overtime.portal_overtime_form', {
            **self._overtime_format_values(),
            'employee': employee,
            'summary': self._overtime_month_summary(employee),
            'categories': employee.env['tiny.overtime.request']._fields['ot_category']._description_selection(
                request.env),
            'post': post,
            'error': error,
            'page_name': 'overtime_form',
        })

    def _render_overtime(self, overtime, **extra):
        return request.render('tiny_hr_overtime.portal_overtime_detail', {
            **self._overtime_format_values(),
            'overtime': overtime,
            'page_name': 'overtime_detail',
            **extra,
        })

    @http.route('/my/overtime/<int:overtime_id>', auth='user', website=True, type='http')
    def portal_overtime_detail(self, overtime_id, done=None, **kw):
        overtime = self._get_portal_overtime(overtime_id)
        if not overtime:
            raise request.not_found()
        return self._render_overtime(overtime, done=done)

    @http.route('/my/overtime/<int:overtime_id>/cancel', auth='user', website=True, type='http', methods=['POST'])
    def portal_overtime_cancel(self, overtime_id, reason=None, **kw):
        overtime = self._get_portal_overtime(overtime_id)
        if not overtime:
            raise request.not_found()
        try:
            with request.env.cr.savepoint():
                overtime._portal_cancel(reason)
        except UserError as e:
            return self._render_overtime(overtime, error=e.args[0] if e.args else str(e))
        return request.redirect('/my/overtime/%d?done=cancel' % overtime.id)
