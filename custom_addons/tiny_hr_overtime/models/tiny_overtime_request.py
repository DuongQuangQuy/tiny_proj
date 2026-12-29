from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, format_duration

# Trạng thái còn hiệu lực: tính trùng giờ và trần giờ
ACTIVE_STATES = ('draft', 'to_approve', 'approved', 'done')


class TinyOvertimeRequest(models.Model):
    _name = 'tiny.overtime.request'
    _description = "Overtime Request"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, hour_from desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Reference", required=True, readonly=True, copy=False, default='/')
    employee_id = fields.Many2one(
        'hr.employee', string="Employee", required=True, index=True, tracking=True, check_company=True,
        default=lambda self: self.env.user.employee_id)
    company_id = fields.Many2one(
        'res.company', string="Company", compute='_compute_company_id', store=True, readonly=True, index=True)
    department_id = fields.Many2one(
        'hr.department', string="Department", compute='_compute_department_id', store=True, readonly=False)
    approver_id = fields.Many2one(
        'res.users', string="Approver", compute='_compute_approver_id', store=True, readonly=False, tracking=True,
        help="By default the attendance manager of the employee.")
    date = fields.Date(string="Date", required=True, tracking=True, default=fields.Date.context_today)
    hour_from = fields.Float(string="From", required=True, tracking=True)
    hour_to = fields.Float(string="To", required=True, tracking=True, help="An end before the start means the next day.")
    time_start = fields.Datetime(string="Start", compute='_compute_times', store=True)
    time_stop = fields.Datetime(string="Stop", compute='_compute_times', store=True)
    hours_requested = fields.Float(string="Requested Hours", compute='_compute_times', store=True)
    hours_approved = fields.Float(
        string="Approved Hours", tracking=True, copy=False,
        help="Hours paid as overtime. Filled with the requested hours on approval, can be lowered by the approver.")
    overtime_type_id = fields.Many2one(
        'tiny.overtime.type', string="Overtime Type", tracking=True, check_company=True,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help="Suggested from the working schedule of the employee: working day, weekly day off or public holiday.")
    rate = fields.Float(
        string="Rate (%)", tracking=True,
        help="Copied from the overtime type, then kept: changing the type later does not change this request.")
    hours_weighted = fields.Float(
        string="Weighted Hours", compute='_compute_hours_weighted', store=True,
        help="Approved hours multiplied by the rate.")
    ot_category = fields.Selection([
        ('workshop_request', "Workshop request"),
        ('catch_up', "Catch up on schedule"),
    ], string="Overtime Category", required=True, tracking=True)
    description = fields.Text(string="Reason / Work", required=True)
    source = fields.Selection([
        ('portal', "Portal"),
        ('backend', "Backend"),
    ], string="Source", required=True, default='backend', readonly=True)
    state = fields.Selection([
        ('draft', "Draft"),
        ('to_approve', "To Approve"),
        ('approved', "Approved"),
        ('done', "Payroll Closed"),
        ('refused', "Refused"),
        ('cancel', "Cancelled"),
    ], string="Status", required=True, default='draft', readonly=True, copy=False, tracking=True, index=True)
    refuse_reason = fields.Char(string="Refusal Reason", readonly=True, copy=False, tracking=True)
    cancel_reason = fields.Char(string="Cancellation Reason", readonly=True, copy=False, tracking=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')

    _hours_approved_positive = models.Constraint(
        'CHECK (hours_approved >= 0)', "The approved hours cannot be negative.")

    @api.depends('employee_id')
    def _compute_company_id(self):
        for request in self:
            request.company_id = request.employee_id.company_id or self.env.company

    @api.depends('employee_id')
    def _compute_department_id(self):
        for request in self:
            request.department_id = request.employee_id.department_id

    @api.depends('employee_id')
    def _compute_approver_id(self):
        for request in self:
            request.approver_id = request.employee_id.attendance_manager_id

    @api.depends('employee_id', 'date', 'hour_from', 'hour_to')
    def _compute_times(self):
        for request in self:
            if not request.date:
                request.time_start = request.time_stop = False
                request.hours_requested = 0
                continue
            start, stop = request._get_local_period()
            request.time_start = start.astimezone(pytz.utc).replace(tzinfo=None)
            request.time_stop = stop.astimezone(pytz.utc).replace(tzinfo=None)
            request.hours_requested = (stop - start).total_seconds() / 3600

    @api.onchange('employee_id', 'date')
    def _onchange_suggest_overtime_type(self):
        if self.state in (False, 'draft', 'to_approve'):
            self.overtime_type_id = self._get_suggested_type()

    @api.onchange('overtime_type_id')
    def _onchange_overtime_type_id(self):
        if self.overtime_type_id:
            self.rate = self.overtime_type_id.rate

    @api.depends('hours_approved', 'rate', 'state')
    def _compute_hours_weighted(self):
        for request in self:
            paid = request.state in ('approved', 'done')
            request.hours_weighted = request.hours_approved * request.rate / 100 if paid else 0

    @api.depends_context('uid')
    @api.depends('approver_id', 'state')
    def _compute_can_approve(self):
        is_manager = self.env.user.has_group('hr_attendance.group_hr_attendance_user')
        for request in self:
            request.can_approve = request.state == 'to_approve' and (
                is_manager or request.approver_id == self.env.user)

    def _get_tz(self):
        self.ensure_one()
        return pytz.timezone(self.employee_id.tz or self.env.user.tz or 'UTC')

    def _get_local_period(self):
        """(bắt đầu, kết thúc) theo giờ địa phương của nhân viên, có tz.
        Giờ kết thúc nhỏ hơn hoặc bằng giờ bắt đầu là sang ngày hôm sau (tăng ca qua đêm)."""
        self.ensure_one()
        tz = self._get_tz()
        day = datetime.combine(self.date, time.min)
        start = day + timedelta(hours=self.hour_from)
        stop = day + timedelta(hours=self.hour_to)
        if stop <= start:
            stop += timedelta(days=1)
        return tz.localize(start), tz.localize(stop)

    def _get_day_type(self):
        """Loại ngày của phiếu: ngày lễ, ngày làm việc hoặc ngày nghỉ hằng tuần theo lịch làm việc của nhân viên."""
        self.ensure_one()
        if not self.date or not self.employee_id:
            return False
        employee = self.employee_id.sudo()
        calendar = employee.resource_calendar_id or employee.company_id.resource_calendar_id
        tz = self._get_tz()
        day_start = tz.localize(datetime.combine(self.date, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        day_stop = day_start + timedelta(days=1)
        # Ngày lễ chung của công ty: nghỉ không gắn nhân viên cụ thể
        holiday = self.env['resource.calendar.leaves'].sudo().search_count([
            ('resource_id', '=', False),
            ('company_id', 'in', (False, employee.company_id.id)),
            ('calendar_id', 'in', (False, calendar.id)),
            ('date_from', '<', day_stop),
            ('date_to', '>', day_start),
        ], limit=1)
        if holiday:
            return 'holiday'
        if calendar and not calendar.flexible_hours and not calendar._works_on_date(self.date):
            return 'weekend'
        return 'workday'

    def _get_suggested_type(self):
        """Loại tăng ca theo loại ngày, ưu tiên loại riêng của công ty."""
        self.ensure_one()
        day_type = self._get_day_type()
        if not day_type:
            return self.env['tiny.overtime.type']
        return self.env['tiny.overtime.type'].search(
            [('day_type', '=', day_type), ('company_id', 'in', (False, self.company_id.id))],
            order='company_id, sequence, id', limit=1)

    def _set_suggested_type(self):
        """Chọn loại tăng ca theo ngày và chép tỷ lệ, cho phiếu chưa duyệt."""
        for request in self.filtered(lambda r: r.state in ('draft', 'to_approve')):
            overtime_type = request._get_suggested_type()
            super(TinyOvertimeRequest, request).write(
                {'overtime_type_id': overtime_type.id, 'rate': overtime_type.rate})

    @api.constrains('hour_from', 'hour_to')
    def _check_hours(self):
        for request in self:
            if not (0 <= request.hour_from < 24 and 0 <= request.hour_to < 24):
                raise ValidationError(_("Overtime hours must be between 00:00 and 23:59."))
            if float_compare(request.hour_from, request.hour_to, precision_digits=4) == 0:
                raise ValidationError(_("The end time must be different from the start time."))

    @api.constrains('employee_id', 'time_start', 'time_stop', 'state')
    def _check_overlap(self):
        for request in self.filtered(lambda r: r.state in ACTIVE_STATES):
            overlap = self.search([
                ('id', '!=', request.id),
                ('employee_id', '=', request.employee_id.id),
                ('state', 'in', ACTIVE_STATES),
                ('time_start', '<', request.time_stop),
                ('time_stop', '>', request.time_start),
            ], limit=1)
            if overlap:
                raise ValidationError(_(
                    "%(employee)s already has overtime %(reference)s on %(date)s that overlaps this period.",
                    employee=request.employee_id.name, reference=overlap.name,
                    date=overlap.date.strftime('%d/%m/%Y')))

    @api.constrains('hours_approved', 'hours_requested')
    def _check_hours_approved(self):
        for request in self:
            if float_compare(request.hours_approved, request.hours_requested, precision_digits=2) > 0:
                raise ValidationError(_("The approved hours cannot exceed the requested hours."))

    def _check_limits(self):
        """Trần giờ tăng ca theo ngày và theo tháng của công ty, tính cả phiếu chờ duyệt."""
        for request in self:
            company = request.company_id
            others = Domain('employee_id', '=', request.employee_id.id) \
                & Domain('state', 'in', ('to_approve', 'approved', 'done')) \
                & Domain('id', '!=', request.id)
            limits = [
                (company.overtime_max_hours_day, request.date, request.date,
                 _("Overtime on %s", request.date.strftime('%d/%m/%Y'))),
                (company.overtime_max_hours_month, request.date.replace(day=1),
                 request.date + relativedelta(day=31), _("Overtime in %s", request.date.strftime('%m/%Y'))),
            ]
            for limit, date_from, date_to, label in limits:
                if not limit:
                    continue
                groups = self._read_group(
                    others & Domain('date', '>=', date_from) & Domain('date', '<=', date_to),
                    aggregates=['hours_requested:sum'])
                total = (groups[0][0] or 0) + request.hours_requested
                if float_compare(total, limit, precision_digits=2) > 0:
                    raise UserError(_(
                        "%(label)s would be %(total)s hours, over the limit of %(limit)s hours.",
                        label=label, total=format_duration(total), limit=format_duration(limit)))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'tiny.overtime.request', sequence_date=vals.get('date')) or '/'
        requests = super().create(vals_list)
        for request, vals in zip(requests, vals_list):
            if not vals.get('overtime_type_id'):
                request._set_suggested_type()
            elif 'rate' not in vals:
                super(TinyOvertimeRequest, request).write({'rate': request.overtime_type_id.rate})
        return requests

    def write(self, vals):
        # Phiếu đã chốt lương bị khoá, chỉ đổi trạng thái qua nút Bỏ chốt
        if self.filtered(lambda r: r.state == 'done') and set(vals) - {'state', 'message_main_attachment_id'} \
                and not self.env.context.get('tiny_overtime_reopen'):
            raise UserError(_("Overtime closed for payroll cannot be modified."))
        if vals.get('overtime_type_id') and 'rate' not in vals:
            vals = {**vals, 'rate': self.env['tiny.overtime.type'].browse(vals['overtime_type_id']).rate}
        res = super().write(vals)
        if ('date' in vals or 'employee_id' in vals) and 'overtime_type_id' not in vals:
            self._set_suggested_type()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if self.filtered(lambda r: r.state not in ('draft', 'cancel')):
            raise UserError(_("Only draft or cancelled overtime requests can be deleted."))

    def _check_can_approve(self):
        if self.filtered(lambda r: not r.can_approve):
            raise AccessError(_("Only the approver of the employee or an attendance officer for all employees "
                                "can approve or refuse this overtime."))

    def _schedule_approval_activity(self):
        for request in self.filtered('approver_id'):
            request.activity_schedule(
                'mail.mail_activity_data_todo', user_id=request.approver_id.id,
                summary=_("Approve overtime of %s", request.employee_id.name))

    def action_submit(self):
        if self.filtered(lambda r: r.state != 'draft'):
            raise UserError(_("Only draft overtime requests can be submitted."))
        self._check_limits()
        self.write({'state': 'to_approve'})
        self._schedule_approval_activity()

    def action_approve(self):
        to_approve = self.filtered(lambda r: r.state == 'to_approve')
        to_approve._check_can_approve()
        for request in to_approve:
            request.write({
                'state': 'approved',
                'hours_approved': request.hours_approved or request.hours_requested,
            })
        to_approve.activity_feedback(['mail.mail_activity_data_todo'])
        return True

    def action_refuse(self):
        return {
            'name': _("Refuse Overtime"),
            'type': 'ir.actions.act_window',
            'res_model': 'tiny.overtime.refuse.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_ids': self.ids},
        }

    def _do_refuse(self, reason):
        self._check_can_approve()
        self.write({'state': 'refused', 'refuse_reason': reason, 'hours_approved': 0})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_cancel(self):
        if self.filtered(lambda r: r.state not in ('draft', 'to_approve', 'approved')):
            raise UserError(_("Only draft, waiting or approved overtime can be cancelled."))
        self.write({'state': 'cancel'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_draft(self):
        if self.filtered(lambda r: r.state not in ('refused', 'cancel')):
            raise UserError(_("Only refused or cancelled overtime can be reset to draft."))
        self.write({'state': 'draft', 'refuse_reason': False, 'cancel_reason': False, 'hours_approved': 0})

    def action_close_payroll(self):
        """Chốt lương: khoá các phiếu đã duyệt, sau đó không sửa được nữa."""
        if not self.env.user.has_group('hr_attendance.group_hr_attendance_manager'):
            raise AccessError(_("Only attendance administrators can close overtime for payroll."))
        self.filtered(lambda r: r.state == 'approved').write({'state': 'done'})
        return True

    def action_reopen_payroll(self):
        if not self.env.user.has_group('hr_attendance.group_hr_attendance_manager'):
            raise AccessError(_("Only attendance administrators can reopen overtime closed for payroll."))
        self.filtered(lambda r: r.state == 'done').with_context(tiny_overtime_reopen=True).write(
            {'state': 'approved'})
        return True

    # ------------------------------------------------------------
    # Portal
    # ------------------------------------------------------------

    def _can_portal_cancel(self):
        self.ensure_one()
        return self.state == 'to_approve'

    def _portal_cancel(self, reason):
        self.ensure_one()
        reason = (reason or '').strip()
        if not self._can_portal_cancel():
            raise UserError(_("This overtime can no longer be cancelled. Please contact your manager."))
        if not reason:
            raise UserError(_("Please enter the reason for the cancellation."))
        self.write({'state': 'cancel', 'cancel_reason': reason})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    # ------------------------------------------------------------
    # Tính lương
    # ------------------------------------------------------------

    @api.model
    def _get_overtime_summary(self, date_from, date_to, employees=None, states=('approved', 'done')):
        """Tổng hợp giờ tăng ca để tính lương.

        :return: {employee: {type code: {'hours', 'weighted_hours', 'rate'}}}, rate là tỷ lệ trên phiếu
            nên một loại OT có thể có nhiều tỷ lệ nếu danh mục đổi giữa kỳ: khi đó khoá là "code@rate".
        """
        domain = Domain('date', '>=', date_from) & Domain('date', '<=', date_to) & Domain('state', 'in', list(states))
        if employees is not None:
            domain &= Domain('employee_id', 'in', employees.ids)
        result = {}
        for employee, overtime_type, rate, hours, weighted in self._read_group(
                domain, ['employee_id', 'overtime_type_id', 'rate'], ['hours_approved:sum', 'hours_weighted:sum']):
            per_type = result.setdefault(employee, {})
            key = overtime_type.code or 'OT'
            if key in per_type and per_type[key]['rate'] != rate:
                key = '%s@%g' % (key, rate)
            values = per_type.setdefault(key, {'hours': 0.0, 'weighted_hours': 0.0, 'rate': rate})
            values['hours'] += hours
            values['weighted_hours'] += weighted
        return result
