from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class MrpWorkorderImage(models.Model):
    """Ảnh công đoạn gửi cho công đoạn khác cùng lệnh sản xuất (gửi/nhận trên portal lệnh công việc)."""
    _name = 'mrp.workorder.image'
    _description = 'Work Order Image'
    _order = 'id desc'

    workorder_id = fields.Many2one('mrp.workorder', string='From Work Order', required=True,
                                   ondelete='cascade', index=True)
    target_workorder_id = fields.Many2one('mrp.workorder', string='To Work Order', required=True,
                                          ondelete='cascade', index=True)
    production_id = fields.Many2one(related='workorder_id.production_id', store=True, index=True)
    company_id = fields.Many2one(related='workorder_id.company_id', store=True)
    user_id = fields.Many2one('res.users', string='Sent By', default=lambda self: self.env.user)
    note = fields.Char(string='Note')
    # Ảnh chụp điện thoại thường rất lớn, thu nhỏ còn 1920px khi lưu
    image = fields.Image(string='Image', max_width=1920, max_height=1920, required=True)
    image_256 = fields.Image(related='image', max_width=256, max_height=256, store=True)

    @api.constrains('workorder_id', 'target_workorder_id')
    def _check_target_workorder(self):
        for record in self:
            if record.workorder_id == record.target_workorder_id:
                raise ValidationError(_('A work order cannot send images to itself.'))
            if record.workorder_id.production_id != record.target_workorder_id.production_id:
                raise ValidationError(_('Images can only be sent to a work order of the same manufacturing order.'))
