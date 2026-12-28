from dateutil.relativedelta import relativedelta

from odoo import fields, models, _
from odoo.exceptions import UserError
from odoo.fields import Domain


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _get_portal_leave_types(self):
        """Loại nghỉ nhân viên chọn được: loại không cần cấp phép và loại đã được cấp phép.
        Phép của năm trước, năm sau vẫn hiện (khai báo bù, xin trước cho đầu năm sau); còn đủ phép
        trong ngày xin nghỉ hay không do hr.leave kiểm tra khi tạo đơn."""
        self.ensure_one()
        today = fields.Date.today()
        allocations = self.env['hr.leave.allocation'].search([
            ('employee_id', '=', self.id),
            ('state', '=', 'validate'),
            ('date_from', '<=', today + relativedelta(years=1)),
            '|', ('date_to', '=', False), ('date_to', '>=', today - relativedelta(years=1)),
        ])
        # Chạy bằng sudo nên phải tự lọc công ty, quốc gia như record rule của hr.leave.type
        domain = Domain('company_id', '=', self.company_id.id) | (
            Domain('company_id', '=', False) & Domain('country_id', 'in', [False, self.company_id.country_id.id]))
        domain &= Domain('requires_allocation', '=', False) | Domain('id', 'in', allocations.holiday_status_id.ids)
        return self.env['hr.leave.type'].search(domain, order='sequence, id')

    def _get_portal_leave_balances(self):
        """Số phép tính đến hôm nay của các loại nghỉ cần cấp phép."""
        self.ensure_one()
        data = self._get_portal_leave_types().get_allocation_data(self)[self]
        return [{'name': name, **values} for name, values, *__ in data if values['max_leaves']]

    def _portal_request_time_off(self, vals, attachments=()):
        """Tạo đơn xin nghỉ từ portal, các kiểm tra và quy trình duyệt là của hr.leave.

        :param vals: giá trị của hr.leave, không gồm nhân viên
        :param attachments: danh sách giá trị {'name', 'raw'} của giấy tờ kèm theo
        """
        self.ensure_one()
        # Bấm đúp nút gửi: yêu cầu sau báo lỗi, không tạo hai đơn
        self.lock_for_update(allow_referencing=True)
        vals = {**vals, 'employee_id': self.id}
        # Kiểm tra trước khi tạo để không gửi thông báo cho người duyệt
        new_leave = self.env['hr.leave'].new(vals)
        # Ngày đã duyệt nghỉ cũng tính là 0 ngày làm việc, nên phải báo trùng đơn trước
        if new_leave.dashboard_warning_message:
            raise UserError(new_leave.dashboard_warning_message)
        if not new_leave.number_of_days:
            raise UserError(_("You are not scheduled to work during this period, so no time off is needed."))
        leave = self.env['hr.leave'].create(vals)
        self.env['ir.attachment'].create([
            {**attachment, 'res_model': leave._name, 'res_id': leave.id} for attachment in attachments])
        return leave
