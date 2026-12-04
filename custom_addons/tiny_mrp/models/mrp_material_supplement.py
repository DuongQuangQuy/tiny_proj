from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class MrpMaterialSupplement(models.Model):
    """Phiếu xuất bù NVL: công đoạn yêu cầu xuất thêm NVL do sai sót sau khi kho đã xác nhận.
    Lưu lại để đối chiếu, xử lý trách nhiệm. Nhân viên kho xác nhận trên portal hoặc backend."""
    _name = 'mrp.material.supplement'
    _description = 'Material Supplement Slip'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string='Reference', required=True, readonly=True, copy=False, default='/')
    workorder_id = fields.Many2one('mrp.workorder', string='Work Order', required=True, index=True,
                                   ondelete='restrict', tracking=True)
    production_id = fields.Many2one('mrp.production', string='Manufacturing Order', required=True, index=True,
                                    ondelete='restrict', compute='_compute_production_id', store=True,
                                    readonly=False, precompute=True)
    company_id = fields.Many2one(related='production_id.company_id', store=True)
    user_id = fields.Many2one('res.users', string='Created By', required=True, index=True,
                              default=lambda self: self.env.user, tracking=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today, tracking=True)
    reason = fields.Text(string='Reason', required=True)
    # Nhân viên: mặc định là người tạo phiếu, không sửa được
    employee_user_id = fields.Many2one('res.users', string='Employee', index=True, readonly=True,
                                       default=lambda self: self.env.user)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed'), ('cancel', 'Cancelled')],
                             string='Status',
                             default='draft', required=True, copy=False, tracking=True)
    confirm_user_id = fields.Many2one('res.users', string='Confirmed By', readonly=True, copy=False)
    confirm_date = fields.Datetime(string='Confirmed On', readonly=True, copy=False)
    cancel_user_id = fields.Many2one('res.users', string='Cancelled By', readonly=True, copy=False)
    cancel_date = fields.Datetime(string='Cancelled On', readonly=True, copy=False)
    line_ids = fields.One2many('mrp.material.supplement.line', 'supplement_id', string='Materials', copy=True)
    can_confirm = fields.Boolean(string='Can Confirm', compute='_compute_can_confirm')
    can_cancel = fields.Boolean(string='Can Cancel', compute='_compute_can_confirm')

    @api.depends('workorder_id')
    def _compute_production_id(self):
        for record in self:
            record.production_id = record.workorder_id.production_id

    @api.depends_context('uid')
    def _compute_can_confirm(self):
        user = self.env.user
        for record in self:
            record.can_confirm = user.is_mrp_stock and record.state == 'draft'
            record.can_cancel = record._user_can_cancel(user)

    def _user_can_cancel(self, user):
        """Hủy phiếu: chỉ phiếu nháp; người tạo hoặc NV kho được hủy."""
        self.ensure_one()
        if self.state != 'draft':
            return False
        return bool(user.is_mrp_stock or user._is_superuser() or self.user_id == user)

    @api.constrains('workorder_id', 'production_id')
    def _check_production(self):
        for record in self:
            if record.workorder_id.production_id != record.production_id:
                raise ValidationError(_('The work order must belong to the manufacturing order of the slip.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('mrp.material.supplement') or '/'
        return super().create(vals_list)

    def action_confirm(self):
        """Chỉ nhân viên kho (Is MRP Warehouse Staff) xác nhận phiếu."""
        if not self.env.user.is_mrp_stock and not self.env.user._is_superuser():
            raise UserError(_('Only warehouse staff can confirm material supplement slips.'))
        for record in self:
            if record.state != 'draft':
                raise UserError(_('Only draft slips can be confirmed (%s).', record.name))
            if not record.line_ids:
                raise UserError(_('Slip %s has no materials.', record.name))
        self.write({'state': 'confirmed', 'confirm_user_id': self.env.user.id,
                    'confirm_date': fields.Datetime.now()})
        return True

    def action_cancel(self):
        user = self.env.user
        for record in self:
            if record.state != 'draft':
                raise UserError(_('Only draft slips can be cancelled (%s).', record.name))
            if not record._user_can_cancel(user):
                raise UserError(_('You are not allowed to cancel slip %s.', record.name))
        self.write({'state': 'cancel', 'cancel_user_id': user.id, 'cancel_date': fields.Datetime.now()})
        return True

    def unlink(self):
        if any(record.state == 'confirmed' for record in self):
            raise UserError(_('Confirmed material supplement slips cannot be deleted.'))
        return super().unlink()


class MrpMaterialSupplementLine(models.Model):
    _name = 'mrp.material.supplement.line'
    _description = 'Material Supplement Line'

    supplement_id = fields.Many2one('mrp.material.supplement', string='Slip', required=True, ondelete='cascade',
                                    index=True)
    product_id = fields.Many2one('product.product', string='Product', required=True)
    product_uom_id = fields.Many2one(related='product_id.uom_id', string='Unit')
    quantity = fields.Float(string='Quantity', required=True, default=1, digits='Product Unit')

    @api.constrains('quantity')
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_('The quantity must be greater than 0.'))


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    supplement_ids = fields.One2many('mrp.material.supplement', 'production_id', string='Material Supplements')
    supplement_count = fields.Integer(string='Material Supplement Count', compute='_compute_supplement_count')

    @api.depends('supplement_ids')
    def _compute_supplement_count(self):
        for production in self:
            production.supplement_count = len(production.supplement_ids)

    def _get_supplement_moves(self):
        """Dòng NVL của lệnh điền sẵn lên phiếu xuất bù: bỏ dòng huỷ và dòng số lượng 0."""
        return self.move_raw_ids.filtered(lambda m: m.state != 'cancel' and m.product_uom_qty)

    def action_view_supplements(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('tiny_mrp.action_mrp_material_supplement')
        action['domain'] = [('production_id', '=', self.id)]
        action['context'] = {'create': False}
        return action
