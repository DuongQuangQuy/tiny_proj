import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    # Danh sách vải lót được phép chọn trên dòng NVL vải lót (theo vải có setup Vải lót)
    lining_product_ids = fields.Many2many('product.product', compute='_compute_lining_product_ids',
                                          string='Allowed Lining Fabrics')

    @api.depends('move_raw_ids.product_id')
    def _compute_lining_product_ids(self):
        for production in self:
            lining_tmpls = production.move_raw_ids.product_id.product_tmpl_id.lining_tmpl_ids
            if lining_tmpls:
                production.lining_product_ids = lining_tmpls.product_variant_ids
            else:
                production.lining_product_ids = self.env['product.product'].search(
                    [('categ_id.is_lining', '=', True)])

    # Tên đầy đủ hiển thị trên list, form và portal: số lệnh + số đơn + tên khách ở công ty thương mại
    full_name = fields.Char(string='Full Name', compute='_compute_full_name', store=True, index='trigram')

    @api.depends('name')
    def _compute_full_name(self):
        for production in self:
            production.full_name = production._prepare_full_name()

    def _prepare_full_name(self):
        """Mặc định là số lệnh, tiny_sale_mrp bổ sung số đơn và tên khách của đơn gốc."""
        self.ensure_one()
        return self.name or ''

    # Mức ưu tiên theo master (cùng master với công đoạn), hiển thị trên portal lệnh sản xuất cho kho xác nhận.
    # Nhãn khác 'Priority' vì trường sao chuẩn `priority` đã dùng nhãn đó.
    priority_id = fields.Many2one('mrp.workorder.priority', string='Priority Level', index=True,
                                  ondelete='restrict', tracking=True)

    def _is_top_priority(self):
        """Lệnh có mức ưu tiên cao nhất (thứ tự đầu trong master): portal hiện badge đỏ."""
        self.ensure_one()
        return bool(self.priority_id) and self.priority_id == self.env['mrp.workorder.priority'].sudo().search([], limit=1)

    def _default_user_stock(self):
        return self.env['res.users'].search(['|', ('is_mrp_stock', '=', True), ('is_mrp_pattern', '=', True)])

    user_mrp_stock_ids = fields.Many2many('res.users', 'user_mrp_stock_production_rel', string='Warehouse Staff',
                                           default=_default_user_stock)

    # Lệnh rập phụ kiểu cũ (MO con). Quy trình mới dùng công đoạn rập, trường này chỉ giữ cho dữ liệu cũ.
    is_mrp_pattern = fields.Boolean(string='Is Pattern MRP', default=False)
    state_stock = fields.Selection([('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('cancel', 'Cancelled')
    ], string='Warehouse MRP Status', default='draft')
    state_pattern = fields.Selection([('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('cancel', 'Cancelled')
    ], string='Pattern MRP Status', default='draft')
    has_pattern_workorder = fields.Boolean(string='Has Pattern Work Order', compute='_compute_pattern_workorders')
    pattern_workorders_done = fields.Boolean(string='Pattern Done', compute='_compute_pattern_workorders')
    need_pattern_confirm = fields.Boolean(string='Pattern Confirmation Required', compute='_compute_pattern_workorders')

    # Công đoạn xong sau cùng (theo thứ tự công đoạn), VD xong rập, cắt, may thì là "May".
    # Hiện trên list lệnh sản xuất và portal dạng "Đã xong May"
    last_done_workorder_name = fields.Char(
        string='Last Done Work Order', compute='_compute_last_done_workorder_name', store=True,
        help='The last work order (in work order order) of this manufacturing order that is done.')

    @api.depends('workorder_ids.state', 'workorder_ids.name', 'workorder_ids.sequence')
    def _compute_last_done_workorder_name(self):
        for production in self:
            production.last_done_workorder_name = production._get_last_done_workorder().name or False

    def _get_last_done_workorder(self):
        self.ensure_one()
        done = self.workorder_ids.filtered(lambda wo: wo.state == 'done')
        return done.sorted(lambda wo: (wo.sequence, wo.id))[-1:]

    def _get_last_done_badge_class(self):
        """Màu badge "Đã xong ..." trên portal: xong công đoạn rập (khu vực rập) màu vàng để kho thấy lệnh cần xuất kho."""
        self.ensure_one()
        return 'bg-warning text-dark' if self._get_last_done_workorder().is_pattern else 'bg-success'

    @api.depends('workorder_ids.is_pattern', 'workorder_ids.state')
    def _compute_pattern_workorders(self):
        for production in self:
            pattern_wos = production.workorder_ids.filtered('is_pattern')
            production.has_pattern_workorder = bool(pattern_wos)
            production.pattern_workorders_done = all(wo.state in ('done', 'cancel') for wo in pattern_wos)
            production.need_pattern_confirm = bool(pattern_wos) or bool(production._get_children())

    def action_confirm_pattern(self):
        """Nhân viên rập xác nhận đã nhập xong số lượng NVL sau khi công đoạn rập hoàn thành."""
        for production in self:
            if production.state not in ('confirmed', 'progress'):
                raise UserError(_('The manufacturing order is not confirmed, the pattern cannot be confirmed.'))
            if not production.pattern_workorders_done:
                raise UserError(_('The pattern work order is not finished yet.'))
            production.state_pattern = 'confirmed'

    def action_confirm_stock(self):
        for production in self:
            if production.state == 'draft':
                raise UserError(_('The manufacturing order is not confirmed, the warehouse cannot confirm.'))
            # Lệnh không có công đoạn rập (hay lệnh rập con kiểu cũ) thì không có bước xác nhận rập
            if production.need_pattern_confirm and production.state_pattern != 'confirmed':
                raise UserError(_('The warehouse can only confirm once the pattern and material quantities have been confirmed.'))
            production.state_stock = 'confirmed'

    def action_done_pattern(self):
        for production in self:
            if not production.is_mrp_pattern:
                raise UserError(_('Only pattern orders can be completed here.'))
            if production.state in ('done', 'cancel'):
                raise UserError(_('The manufacturing order is already done or cancelled.'))
            production.with_context(skip_immediate=True, skip_backorder=True).button_mark_done()

    @api.model_create_multi
    def create(self, vals_list):
        productions = super().create(vals_list)
        productions._apply_matching_zipper()
        return productions

    def write(self, vals):
        res = super().write(vals)
        if {'move_raw_ids', 'bom_id', 'product_id'} & set(vals):
            self._apply_matching_zipper()
        return res

    def _apply_matching_zipper(self):
        """Thay NVL dây kéo theo màu dây kéo liên kết với vải, giữ biến thể (ngắn/dài) theo BOM."""
        for production in self.filtered(lambda p: p.state == 'draft'):
            raws = production.move_raw_ids.filtered(lambda m: m.state == 'draft')
            fabric = raws.product_id.filtered('matching_zipper_tmpl_id')[:1]
            if not fabric:
                continue
            variants = fabric.matching_zipper_tmpl_id.product_variant_ids
            for move in raws.filtered(lambda m: m.product_id.is_zipper):
                attr_values = move.product_id.product_template_attribute_value_ids.product_attribute_value_id
                new_zipper = variants.filtered(
                    lambda p: p.product_template_attribute_value_ids.product_attribute_value_id == attr_values)[:1]
                if new_zipper and new_zipper != move.product_id:
                    move.product_id = new_zipper

    def action_confirm(self):
        self._apply_matching_zipper()
        return super().action_confirm()
