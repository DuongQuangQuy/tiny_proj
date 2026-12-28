from odoo import http, _
from odoo.exceptions import AccessError
from odoo.http import request
from odoo.addons.hr_attendance.controllers.main import HrAttendance


class HrAttendanceSystray(HrAttendance):

    @http.route()
    def systray_attendance(self, latitude=False, longitude=False):
        """Route của core chạy sudo và không kiểm tra vị trí, nên tài khoản portal gọi thẳng vào là bỏ qua được GPS."""
        if request.env.user.share:
            raise AccessError(_("Please check in and check out from the portal attendance page."))
        return super().systray_attendance(latitude=latitude, longitude=longitude)
