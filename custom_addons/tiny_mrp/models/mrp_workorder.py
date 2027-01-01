import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    user_mrp_ids = fields.Many2many('res.users', 'mrp_workorder_user_mrp_rel', string='Operators',
                                    compute='_compute_user_mrp_ids', store=True, readonly=False)
    reason_ids = fields.One2many('mrp.pause.reason', 'workorder_id', string='Pause Reasons')
    # Mức ưu tiên cấu hình trên công đoạn của lệnh sản xuất, hiển thị ra portal cho nhân viên
    priority_id = fields.Many2one('mrp.workorder.priority', string='Priority', index=True, ondelete='restrict')
    is_pattern = fields.Boolean(string='Pattern Work Order', compute='_compute_is_pattern', store=True, readonly=False)
    # Công đoạn bỏ qua vì đã có sẵn: hoàn thành không ghi giờ làm, không tính KPI
    is_passed = fields.Boolean(string='Passed (no KPI)', copy=False, readonly=True)
    # Ảnh gửi qua lại giữa các công đoạn cùng lệnh sản xuất
    sent_image_ids = fields.One2many('mrp.workorder.image', 'workorder_id', string='Sent Images')
    received_image_ids = fields.One2many('mrp.workorder.image', 'target_workorder_id', string='Received Images')

    @api.depends('workcenter_id', 'workcenter_id.user_mrp_ids')
    def _compute_user_mrp_ids(self):
        for record in self:
            record.user_mrp_ids = record.workcenter_id.user_mrp_ids

    @api.depends('operation_id.is_pattern', 'workcenter_id.is_pattern')
    def _compute_is_pattern(self):
        for record in self:
            # Work order thêm tay không có công đoạn BOM thì lấy theo khu vực sản xuất
            record.is_pattern = (record.operation_id or record.workcenter_id).is_pattern

    def write(self, vals):
        # Core ghi lại workcenter_id dù khu vực không đổi khi tự lên lịch công đoạn (_plan_workorder, chạy mỗi lần lưu
        # lệnh đã lên kế hoạch). ORM coi đó là đổi khu vực và tính lại nhân viên thực hiện, cờ rập theo khu vực,
        # làm mất giá trị sửa tay. Bỏ workcenter_id với các công đoạn không đổi khu vực.
        if 'workcenter_id' in vals:
            unchanged = self.filtered(lambda wo: wo.workcenter_id.id == vals['workcenter_id'])
            if unchanged:
                other_vals = {name: value for name, value in vals.items() if name != 'workcenter_id'}
                super(MrpWorkorder, unchanged).write(other_vals)
                changed = self - unchanged
                return super(MrpWorkorder, changed).write(vals) if changed else True
        return super().write(vals)

    def _get_image_target_workorders(self):
        """Các công đoạn khác cùng lệnh sản xuất có thể nhận ảnh từ công đoạn này."""
        self.ensure_one()
        return (self.production_id.workorder_ids - self).filtered(
            lambda wo: wo.state != 'cancel').sorted(lambda wo: (wo.sequence, wo.id))

    def _get_flow_block_reason(self):
        """Lý do công đoạn này chưa được phép bắt đầu theo quy trình rập -> NVL -> kho, hoặc False."""
        self.ensure_one()
        if self.is_pattern:
            return False
        production = self.production_id
        if production.is_mrp_pattern:
            # Lệnh rập phụ kiểu cũ: giữ nguyên cách chạy trước đây
            return False
        if not production.pattern_workorders_done:
            return _('The pattern work order is not finished yet.')
        if production.need_pattern_confirm and production.state_pattern != 'confirmed':
            return _('The material quantities after pattern-making have not been confirmed.')
        if production.state_stock != 'confirmed':
            return _('The warehouse has not confirmed yet.')
        return False

    def action_pass(self):
        """Pass công đoạn đã có sẵn: hoàn thành ngay, không ghi giờ làm, đánh dấu không tính KPI."""
        for workorder in self:
            if workorder.state in ('done', 'cancel'):
                raise UserError(_('Work order "%s" is already finished or cancelled.', workorder.name))
            if workorder.time_ids.filtered(lambda t: not t.date_end):
                raise UserError(_('Work order "%s" has a running session, please pause it before passing.', workorder.name))
            reason = workorder._get_flow_block_reason()
            if reason:
                raise UserError(_('Cannot pass work order "%(name)s": %(reason)s',
                                  name=workorder.name, reason=reason))
        self.write({'is_passed': True})
        return self.button_finish()

    def button_start(self, *args, **kwargs):
        for workorder in self:
            reason = workorder._get_flow_block_reason()
            if reason:
                raise UserError(_('Cannot start work order "%(name)s": %(reason)s',
                                  name=workorder.name, reason=reason))
        return super().button_start(*args, **kwargs)

    def _should_start_timer(self):
        if self.env.context.get('portal_user_id'):
            return True
        return super()._should_start_timer()
