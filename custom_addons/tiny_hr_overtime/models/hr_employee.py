from odoo import models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _portal_request_overtime(self, vals):
        """Tạo phiếu tăng ca từ portal và gửi duyệt luôn.

        :param vals: giá trị của tiny.overtime.request, không gồm nhân viên
        """
        self.ensure_one()
        # Bấm đúp nút gửi: yêu cầu sau chờ yêu cầu trước xong rồi báo trùng giờ, không tạo hai phiếu
        self.lock_for_update(allow_referencing=True)
        overtime = self.env['tiny.overtime.request'].create({**vals, 'employee_id': self.id, 'source': 'portal'})
        overtime.action_submit()
        return overtime
