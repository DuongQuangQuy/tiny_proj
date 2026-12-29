from odoo import models


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _get_portal_overtime_employee(self):
        """Nhân viên (sudo) dùng để đăng ký tăng ca trên portal.
        Không dùng employee_id: trường đó theo công ty của website, có thể khác công ty của nhân viên."""
        self.ensure_one()
        employees = self.env['hr.employee'].sudo().search([('user_id', '=', self.id)], order='id')
        employee = employees.filtered(lambda e: e.company_id == self.sudo().company_id)[:1] or employees[:1]
        return employee.with_company(employee.company_id)
