from odoo import models, _
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _get_attendance_locations(self):
        """Các vị trí nhân viên được điểm danh: của công ty mình và vị trí dùng chung."""
        self.ensure_one()
        return self.env['tiny.attendance.location'].search([('company_id', 'in', (False, self.company_id.id))])

    def _check_attendance_position(self, latitude, longitude, accuracy):
        """Trả về (vị trí gần nhất hợp lệ, khoảng cách mét), không có thì báo lỗi."""
        self.ensure_one()
        locations = self._get_attendance_locations()
        if not locations:
            raise UserError(_("No attendance location has been set up for your company. Please contact your manager."))
        distances = sorted(
            ((location, location._get_distance(latitude, longitude)) for location in locations),
            key=lambda item: item[1])
        in_range = [(location, distance) for location, distance in distances if distance <= location.radius]
        if not in_range:
            location, distance = distances[0]
            raise UserError(_(
                "You are %(distance)s m away from %(location)s, the allowed distance is %(radius)s m.",
                distance=round(distance), location=location.name, radius=location.radius))
        for location, distance in in_range:
            if not location.max_accuracy or accuracy <= location.max_accuracy:
                return location, distance
        raise UserError(_(
            "The GPS signal is too weak (error of %(accuracy)s m). Turn on precise location, move to an open area "
            "and try again.", accuracy=round(accuracy)))

    def _portal_attendance_change(self, action, latitude, longitude, accuracy, device_info=None):
        """Vào ca / ra ca từ portal, chỉ ghi khi GPS nằm trong một vị trí đã cấu hình.

        :param action: 'check_in' hoặc 'check_out', nút người dùng thấy lúc bấm. Khác trạng thái hiện tại
            (bấm đúp, mở hai tab) thì báo lỗi, không tự đảo trạng thái.
        :param device_info: địa chỉ IP, trình duyệt, nếu công ty bật theo dõi thiết bị
        """
        self.ensure_one()
        self.lock_for_update(allow_referencing=True)
        expected = 'check_out' if self.attendance_state == 'checked_in' else 'check_in'
        if action != expected:
            raise UserError(_("Your attendance status has changed. Please check it below and try again."))
        location, distance = self._check_attendance_position(latitude, longitude, accuracy)
        return self._attendance_action_change({
            **(device_info or {}),
            'mode': 'portal',
            'latitude': latitude,
            'longitude': longitude,
            'location': location.name,
            'attendance_location_id': location.id,
            'distance': round(distance),
            'accuracy': round(accuracy),
        })
