from odoo import api, models


class WebsiteMenu(models.Model):
    _inherit = 'website.menu'

    @api.depends_context('uid')
    def _compute_visible(self):
        """Menu điểm danh chỉ hiện với tài khoản đã gắn nhân viên.
        Nhận biết theo url vì bản sao menu của từng website không có xml_id."""
        super()._compute_visible()
        menus = self.filtered(lambda menu: menu.url == '/my/attendance')
        if menus and not self.env.user._get_portal_attendance_employee():
            menus.is_visible = False
