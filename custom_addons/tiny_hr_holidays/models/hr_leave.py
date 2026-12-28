from odoo import fields, models, _
from odoo.exceptions import UserError


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    def _can_portal_cancel(self):
        """Nhân viên hủy được đơn chờ duyệt hoặc đã duyệt, chưa qua ngày bắt đầu nghỉ (giống core).
        Không dùng can_cancel: portal chạy bằng sudo nên trường đó luôn đúng."""
        self.ensure_one()
        today = fields.Date.context_today(self.with_context(tz=self.tz))
        return self.state in ('confirm', 'validate1', 'validate') and self.request_date_from >= today

    def _portal_cancel(self, reason):
        self.ensure_one()
        reason = (reason or '').strip()
        if not self._can_portal_cancel():
            raise UserError(_("This time off can no longer be cancelled. Please contact your manager."))
        if not reason:
            raise UserError(_("Please enter the reason for the cancellation."))
        self._force_cancel(reason, 'mail.mt_note')
