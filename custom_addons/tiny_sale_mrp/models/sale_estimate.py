from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_round


class SaleEstimate(models.Model):
    _name = 'sale.estimate'
    _description = 'Estimate'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(string='Number', required=True, copy=False, readonly=True, default=lambda self: _('New'))
    estimate_type = fields.Selection([
        ('order', 'Order Estimate'),
        ('price', 'Product Pricing'),
    ], string='Estimate Type', required=True, index=True, tracking=True,
        default=lambda self: self.env.context.get('default_estimate_type') or 'order',
        help='Pricing sheets are only for pricing and do not create sales orders.')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('done', 'Price Confirmed'),
        ('ordered', 'Order Created'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', required=True, copy=False, tracking=True, index=True)
    partner_id = fields.Many2one('res.partner', string='Customer', tracking=True, check_company=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id', string='Currency')
    user_id = fields.Many2one('res.users', string='Prepared By', default=lambda self: self.env.user, tracking=True)
    date_estimate = fields.Date(string='Estimate Date', default=fields.Date.context_today, required=True)
    note = fields.Text(string='Notes')
    line_ids = fields.One2many('sale.estimate.line', 'estimate_id', string='Requested Products', copy=True)
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', copy=False, readonly=True, ondelete='set null')
    sale_order_state = fields.Selection(related='sale_order_id.state', string='Order Status')

    amount_cost = fields.Monetary(string='Total Cost', compute='_compute_amounts', store=True)
    amount_total = fields.Monetary(string='Total Sales', compute='_compute_amounts', store=True, tracking=True)
    amount_margin = fields.Monetary(string='Expected Margin', compute='_compute_amounts', store=True)
    usd_currency_id = fields.Many2one(related='company_id.estimate_usd_currency_id', string='USD Currency')
    amount_total_usd = fields.Monetary(
        string='Total Sales (USD)', compute='_compute_amounts', store=True, currency_field='usd_currency_id')

    @api.depends('line_ids.subtotal_cost', 'line_ids.subtotal_price', 'date_estimate',
                 'company_id.estimate_usd_currency_id')
    def _compute_amounts(self):
        for estimate in self:
            estimate.amount_cost = sum(estimate.line_ids.mapped('subtotal_cost'))
            estimate.amount_total = sum(estimate.line_ids.mapped('subtotal_price'))
            estimate.amount_margin = estimate.amount_total - estimate.amount_cost
            estimate.amount_total_usd = self._round_usd(self._convert_to_usd(
                estimate.amount_total, estimate.company_id, estimate.company_id.estimate_usd_currency_id,
                estimate.date_estimate))

    @api.model
    def _round_usd(self, amount):
        """Giá quy đổi USD làm tròn đến hàng đơn vị."""
        return float_round(amount, precision_rounding=1.0)

    @api.model
    def _convert_to_usd(self, amount, company, usd, date):
        """Quy đổi theo tỷ giá Odoo. USD chưa bật hoặc chưa có tỷ giá thì trả 0, không báo lỗi."""
        if not amount or not company or not usd:
            return 0.0
        usd = usd.sudo()
        currency = company.currency_id
        if usd == currency:
            return amount
        if not usd.active:
            return 0.0
        # _convert dùng tỷ giá 1 khi chưa có tỷ giá nào, nên phải tự kiểm tra trước
        has_rate = self.env['res.currency.rate'].sudo().search_count([
            ('currency_id', '=', usd.id),
            ('company_id', 'in', (False, company.root_id.id)),
        ], limit=1)
        if not has_rate:
            return 0.0
        return currency._convert(amount, usd, company, date or fields.Date.context_today(self))

    @api.constrains('estimate_type', 'partner_id')
    def _check_partner_required(self):
        for estimate in self:
            if estimate.estimate_type == 'order' and not estimate.partner_id:
                raise ValidationError(_('Order estimate %s must have a customer.', estimate.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('sale.estimate') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        if 'estimate_type' in vals and any(
                estimate.sale_order_id and estimate.estimate_type != vals['estimate_type'] for estimate in self):
            raise UserError(_('You cannot change the type of an estimate that has a sales order.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_without_order(self):
        if self.filtered('sale_order_id'):
            raise UserError(_('You cannot delete an estimate that has a sales order.'))

    def _get_mrp_company(self):
        return self.env['res.company'].sudo().search([('is_mrp', '=', True)], limit=1)

    def _check_can_create_order(self, mrp_company):
        self.ensure_one()
        if self.estimate_type != 'order':
            raise UserError(_('Pricing sheets cannot create sales orders. Please convert it to an order estimate first.'))
        if self.state != 'draft':
            raise UserError(_('Sales orders can only be created from draft estimates.'))
        if not self.company_id.is_service:
            raise UserError(_('Company %s is not marked as a trading company.', self.company_id.name))
        if not mrp_company:
            raise UserError(_('No manufacturing company is configured (Manufacturing Company on the company form).'))
        if not self.company_id.sudo().estimate_route_ids:
            raise UserError(_('Company %s has no Routes for Estimated Products configured.', self.company_id.name))
        if not self.line_ids:
            raise UserError(_('The estimate has no products.'))
        lines_without_bom = self.line_ids.filtered(lambda line: not line.bom_line_ids)
        if lines_without_bom:
            raise UserError(_('The following products have no bill of materials: %s',
                              ', '.join(lines_without_bom.mapped('name'))))
        self.line_ids._check_mrp_workcenters(mrp_company)

    def _create_mrp_boms(self, mrp_company):
        """Phiếu tính giá: tạo BOM ở công ty sản xuất cho các dòng có NVL, dòng chưa có NVL thì bỏ qua và ghi chú."""
        self.ensure_one()
        if not mrp_company:
            raise UserError(_('No manufacturing company is configured (Manufacturing Company on the company form).'))
        lines = self.line_ids.filtered('bom_line_ids')
        lines._check_mrp_workcenters(mrp_company)
        for line in lines:
            line._sync_product_variant()
            if not line.product_id:
                line._create_or_update_product(mrp_company)
            line._create_bom(mrp_company)
        skipped = self.line_ids - lines
        if skipped:
            self.message_post(body=_('No BoM was created for products without materials: %s',
                                     ', '.join(skipped.mapped('name'))))
        return lines

    def action_create_mrp_bom(self):
        """Nút tạo BOM công ty sản xuất cho phiếu tính giá đã chốt (phiếu chốt trước khi có tạo BOM tự động)."""
        mrp_company = self._get_mrp_company()
        for estimate in self:
            if estimate.estimate_type != 'price' or estimate.state != 'done':
                raise UserError(_('BoMs can only be created from price-confirmed pricing sheets.'))
            if not estimate.line_ids.bom_line_ids:
                raise UserError(_('Pricing sheet %s has no materials to create a BoM.', estimate.name))
            lines = estimate.with_company(estimate.company_id)._create_mrp_boms(mrp_company)
            estimate.message_post(body=_('BoM created in the manufacturing company for: %s',
                                         ', '.join(lines.mapped('name'))))
        return True

    def action_merge_duplicate_products(self):
        """Gộp sản phẩm trùng do nút Tạo BOM tạo ra: dòng chuyển sang sản phẩm cùng tên có trước, tạo lại BOM,
        bảng giá và phiếu khác trỏ sang sản phẩm cũ, xoá bản trùng (không xoá được thì lưu trữ)."""
        if not self.env.user.has_group('sales_team.group_sale_manager'):
            raise UserError(_('Only sales administrators can merge duplicate products.'))
        mrp_company = self._get_mrp_company()
        Template = self.env['product.template'].sudo()
        for estimate in self.with_context(active_test=False):
            estimate = estimate.with_company(estimate.company_id)
            deleted, archived = [], []
            for line in estimate.line_ids.sudo():
                duplicate = line.product_id.product_tmpl_id
                if not duplicate:
                    continue
                original = Template.with_context(active_test=True).search([
                    ('name', '=', duplicate.name),
                    ('company_id', '=', False),
                    ('id', '<', duplicate.id),
                ], order='id', limit=1)
                if not original:
                    continue
                line._merge_into_product(duplicate, original, mrp_company)
                name = duplicate.display_name
                try:
                    with self.env.cr.savepoint():
                        duplicate.unlink()
                    deleted.append(name)
                except Exception:  # noqa: BLE001 - còn chứng từ tham chiếu thì chỉ lưu trữ
                    duplicate.with_context(active_test=False).product_variant_ids.active = False
                    duplicate.active = False
                    archived.append(name)
            if deleted or archived:
                estimate.message_post(body=_(
                    'Merged duplicate products into existing products. Deleted: %(deleted)s. Archived (still referenced): %(archived)s.',
                    deleted=', '.join(deleted) or '-', archived=', '.join(archived) or '-'))
        return True

    def action_create_sale_order(self):
        self.ensure_one()
        mrp_company = self._get_mrp_company()
        self._check_can_create_order(mrp_company)
        estimate = self.with_company(self.company_id)
        for line in estimate.line_ids:
            line._create_or_update_product(mrp_company)
            line._create_bom(mrp_company)
        sale_order = self.env['sale.order'].with_company(self.company_id).create(estimate._prepare_sale_order_vals())
        self.write({'sale_order_id': sale_order.id, 'state': 'ordered'})
        return self.action_view_sale_order()

    def _prepare_sale_order_vals(self):
        self.ensure_one()
        return {
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'user_id': self.user_id.id,
            'origin': self.name,
            'estimate_id': self.id,
            'order_line': [fields.Command.create(line._prepare_sale_line_vals()) for line in self.line_ids],
        }

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Sales Order'),
            'res_model': 'sale.order',
            'view_mode': 'form',
            'res_id': self.sale_order_id.id,
        }

    def _check_order_cancelled(self):
        if any(estimate.sale_order_id and estimate.sale_order_id.state != 'cancel' for estimate in self):
            raise UserError(_('Please cancel the linked sales order first.'))

    def action_cancel(self):
        self._check_order_cancelled()
        self.write({'state': 'cancel'})

    def action_reset_draft(self):
        """Mở lại phiếu để sửa; lần tạo đơn sau dùng lại sản phẩm và thay BOM mới."""
        self._check_order_cancelled()
        self.write({'state': 'draft', 'sale_order_id': False})

    def action_done(self):
        """Chốt giá phiếu tính giá."""
        for estimate in self:
            if estimate.estimate_type != 'price':
                raise UserError(_('Only pricing sheets can have their price confirmed.'))
            if estimate.state != 'draft':
                raise UserError(_('Only draft sheets can have their price confirmed.'))
            if not estimate.line_ids:
                raise UserError(_('The pricing sheet has no products.'))
        self.write({'state': 'done'})
        for estimate in self:
            estimate._push_prices_to_pricelists()

    def _push_prices_to_pricelists(self):
        """Chốt giá: tạo/cập nhật sản phẩm, tạo BOM ở công ty sản xuất rồi đẩy giá chốt vào bảng giá Local,
        RRP quốc tế vào Global."""
        self.ensure_one()
        mrp_company = self._get_mrp_company()
        estimate = self.with_company(self.company_id)
        for line in estimate.line_ids:
            line._create_or_update_product(mrp_company)
            line._push_pricelist_price('local', line.price_unit)
            line._push_pricelist_price('global', line.rrp_intl)
        if mrp_company:
            estimate._create_mrp_boms(mrp_company)

    def action_convert_to_order(self):
        """Chép phiếu tính giá sang phiếu dự toán đơn hàng mới, phiếu gốc giữ nguyên để tra cứu."""
        self.ensure_one()
        if self.estimate_type != 'price' or self.state not in ('draft', 'done'):
            raise UserError(_('Only draft or price-confirmed pricing sheets can be converted.'))
        if not self.partner_id:
            raise UserError(_('Please select a customer on the pricing sheet before converting it to an order estimate.'))
        new_estimate = self.copy({
            'estimate_type': 'order',
            'note': self.note,
        })
        # Dùng lại sản phẩm đã tạo khi chốt giá, tránh tạo trùng sản phẩm lúc tạo đơn bán
        for line, new_line in zip(self.line_ids, new_estimate.line_ids):
            if line.product_id:
                new_line.product_id = line.product_id
        self.message_post(body=_('Converted to order estimate %s.', new_estimate._get_html_link()))
        new_estimate.message_post(body=_('Created from pricing sheet %s.', self._get_html_link()))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Estimates'),
            'res_model': 'sale.estimate',
            'view_mode': 'form',
            'res_id': new_estimate.id,
            'context': {'default_estimate_type': 'order'},
        }


class SaleEstimateLine(models.Model):
    _name = 'sale.estimate.line'
    _description = 'Estimate Requested Product'
    _order = 'estimate_id, sequence, id'

    estimate_id = fields.Many2one(
        'sale.estimate', string='Estimate', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(related='estimate_id.state')
    company_id = fields.Many2one(related='estimate_id.company_id')
    currency_id = fields.Many2one(related='estimate_id.currency_id')

    # Thông tin yêu cầu của khách: chuyển sang sản phẩm mới và dòng đơn hàng
    name = fields.Char(string='Product Name', required=True)
    categ_id = fields.Many2one(
        'product.category', string='Category', required=True,
        default=lambda self: self.env.company.estimate_categ_id or self.env.ref(
            'product.product_category_goods', raise_if_not_found=False))
    uom_id = fields.Many2one(
        'uom.uom', string='Unit', required=True, default=lambda self: self.env.ref('uom.product_uom_unit'))
    product_qty = fields.Float(string='Quantity', required=True, default=1, digits='Product Unit')
    image_1920 = fields.Image(string='Image', max_width=1920, max_height=1920)
    product_size = fields.Char(string='Measurements')
    note = fields.Text(string='Notes')
    code_fabric = fields.Many2one(
        'product.product', string='Fabric Code', domain="[('categ_id.is_main_fabric', '=', True)]")
    product_pattern_id = fields.Many2one('product.product', string='Pattern Code')
    note_pattern = fields.Text(string='Pattern Notes')

    bom_line_ids = fields.One2many('sale.estimate.bom.line', 'estimate_line_id', string='Bill of Materials', copy=True)
    operation_ids = fields.One2many(
        'sale.estimate.operation', 'estimate_line_id', string='Operations', copy=True,
        default=lambda self: self._default_operation_ids())
    material_cost = fields.Monetary(string='Material Cost', compute='_compute_cost', store=True)
    operation_cost = fields.Monetary(string='Operation Cost', compute='_compute_cost', store=True)
    extra_cost = fields.Monetary(string='Other Costs', help='Per unit of product.')
    cost_unit = fields.Monetary(
        string='Unit Cost', compute='_compute_cost', store=True, help='Cost of goods = materials + operations + other costs.')
    # Giá mua từ công ty sản xuất (lên tab Mua hàng của sản phẩm): giá vốn cộng thêm tỷ lệ, sửa tay được
    purchase_markup_rate = fields.Float(
        string='Purchase Price Markup', default=lambda self: self.env.company.estimate_purchase_markup_rate)
    purchase_price = fields.Monetary(
        string='Purchase Price', compute='_compute_purchase_price', store=True, readonly=False, copy=True,
        help='Vendor price of the manufacturing company = Unit cost x (1 + markup), can be edited manually.')

    # ---- Tham số tính giá: mặc định theo công ty, sửa được trên từng dòng ----
    studio_rate = fields.Float(string='Studio Rate', default=lambda self: self.env.company.estimate_studio_rate)
    profit_rate_lv1 = fields.Float(
        string='Profit Rate LV1', default=lambda self: self.env.company.estimate_profit_rate_lv1)
    profit_rate_lv2 = fields.Float(
        string='Profit Rate LV2', default=lambda self: self.env.company.estimate_profit_rate_lv2)
    markup_lv1_1 = fields.Float(string='LV1 Factor (1)', default=lambda self: self.env.company.estimate_markup_lv1_1)
    markup_lv1_2 = fields.Float(string='LV1 Factor (2)', default=lambda self: self.env.company.estimate_markup_lv1_2)
    markup_lv1_3 = fields.Float(string='LV1 Factor (3)', default=lambda self: self.env.company.estimate_markup_lv1_3)
    markup_lv2_1 = fields.Float(string='LV2 Factor (1)', default=lambda self: self.env.company.estimate_markup_lv2_1)
    markup_lv2_2 = fields.Float(string='LV2 Factor (2)', default=lambda self: self.env.company.estimate_markup_lv2_2)
    markup_lv2_3 = fields.Float(string='LV2 Factor (3)', default=lambda self: self.env.company.estimate_markup_lv2_3)
    price_rounding = fields.Monetary(
        string='Final Price Rounding', default=lambda self: self.env.company.estimate_price_rounding)
    showroom_factor_1 = fields.Float(
        string='Mark up 1 Factor', default=lambda self: self.env.company.estimate_showroom_factor_1)
    showroom_factor_2 = fields.Float(
        string='Mark up 2 Factor', default=lambda self: self.env.company.estimate_showroom_factor_2)
    showroom_factor_3 = fields.Float(
        string='Mark up 2 (LV2) Factor', default=lambda self: self.env.company.estimate_showroom_factor_3)
    wsp_rate = fields.Float(string='Wholesale Rate', default=lambda self: self.env.company.estimate_wsp_rate)
    ecom_rate = fields.Float(string='E-commerce Rate', default=lambda self: self.env.company.estimate_ecom_rate)
    wsp2_rate = fields.Float(string='Wholesale Rate 2', default=lambda self: self.env.company.estimate_wsp2_rate)
    usd_currency_id = fields.Many2one(
        'res.currency', string='USD Currency', default=lambda self: self.env.company.estimate_usd_currency_id)

    # ---- AH..AR: giá thành và giá bán đề xuất ----
    studio_cost = fields.Monetary(string='Studio cost', compute='_compute_price_levels', store=True)
    profit_lv1 = fields.Monetary(string='Profit LV1', compute='_compute_price_levels', store=True)
    profit_lv2 = fields.Monetary(string='Profit LV2', compute='_compute_price_levels', store=True)
    total_cost_lv1 = fields.Monetary(string='Total cost LV1', compute='_compute_price_levels', store=True)
    total_cost_lv2 = fields.Monetary(string='Total cost LV2', compute='_compute_price_levels', store=True)
    price_lv1_1 = fields.Monetary(string='LV1 Price (1)', compute='_compute_price_levels', store=True)
    price_lv1_2 = fields.Monetary(string='LV1 Price (2)', compute='_compute_price_levels', store=True)
    price_lv1_3 = fields.Monetary(string='LV1 Price (3)', compute='_compute_price_levels', store=True)
    price_lv2_1 = fields.Monetary(string='LV2 Price (1)', compute='_compute_price_levels', store=True)
    price_lv2_2 = fields.Monetary(string='LV2 Price (2)', compute='_compute_price_levels', store=True)
    price_lv2_3 = fields.Monetary(string='LV2 Price (3)', compute='_compute_price_levels', store=True)

    # ---- AS..AU: bao bì, chỉ tham khảo, không cộng vào giá ----
    packaging_garment_bag = fields.Monetary(
        string='Garment bag', default=lambda self: self.env.company.estimate_packaging_garment_bag)
    packaging_price_tag = fields.Monetary(
        string='Price tag', default=lambda self: self.env.company.estimate_packaging_price_tag)
    packaging_box = fields.Monetary(
        string='Paper Bag / Box', default=lambda self: self.env.company.estimate_packaging_box)
    packaging_total = fields.Monetary(
        string='Packaging', compute='_compute_packaging_total', store=True, help='Reference only, not added to the price.')

    # ---- AV..AY: giá chốt ----
    price_level = fields.Selection(
        [('lv1', 'LV1'), ('lv2', 'LV2')], string='Price Level', default='lv2', required=True)
    price_option = fields.Selection(
        [('1', 'Factor 1'), ('2', 'Factor 2'), ('3', 'Factor 3')], string='Factor', default='1', required=True)
    price_factor_label = fields.Char(string='Selected Factor', compute='_compute_price_factor_label')
    suggested_price = fields.Monetary(string='Suggested Price', compute='_compute_suggested_price', store=True)
    price_unit = fields.Monetary(
        string='Final Price', compute='_compute_price_unit', store=True, readonly=False, copy=True,
        help='Suggested price rounded per the company settings, can be edited manually. This price goes to the sales order.')
    price_manual = fields.Boolean(string='Manual Price', compute='_compute_price_manual')
    rrp_intl = fields.Monetary(string='International RRP')

    # ---- BA..BR: showroom, sỉ, ecommerce ----
    showroom_markup_1 = fields.Monetary(string='Mark up 1', compute='_compute_showroom_markup', store=True)
    showroom_markup_2 = fields.Monetary(string='Mark up 2', compute='_compute_showroom_markup', store=True)
    showroom_markup_3 = fields.Monetary(string='Mark up 2 (LV2)', compute='_compute_showroom_markup', store=True)
    rrp_showroom = fields.Monetary(
        string='RRP showroom', compute='_compute_rrp_showroom', store=True, readonly=False, copy=True,
        help='Defaults to Mark up 2 (LV2) rounded, can be edited manually.')
    wsp_price = fields.Monetary(string='Wholesale Price', compute='_compute_channel_prices', store=True)
    ecom_price = fields.Monetary(string='E-commerce Price', compute='_compute_channel_prices', store=True)
    wsp2_price = fields.Monetary(string='Wholesale Price 2', compute='_compute_channel_prices', store=True)
    profit_ecom_pct = fields.Float(string='LN ecom', compute='_compute_channel_prices', store=True)
    profit_wsp_pct = fields.Float(string='Wholesale Profit', compute='_compute_channel_prices', store=True)
    compare_vn_pct = fields.Float(string='Compare to VN', compute='_compute_channel_prices', store=True)

    # ---- Quy đổi USD theo tỷ giá Odoo ----
    price_unit_usd = fields.Monetary(
        string='Final Price (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')
    rrp_intl_usd = fields.Monetary(
        string='International RRP (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')
    rrp_showroom_usd = fields.Monetary(
        string='RRP showroom (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')
    wsp_price_usd = fields.Monetary(
        string='Wholesale Price (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')
    ecom_price_usd = fields.Monetary(
        string='E-commerce Price (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')
    wsp2_price_usd = fields.Monetary(
        string='Wholesale Price 2 (USD)', compute='_compute_usd', store=True, currency_field='usd_currency_id')

    subtotal_cost = fields.Monetary(string='Total Cost', compute='_compute_subtotals', store=True)
    subtotal_price = fields.Monetary(string='Total Sales', compute='_compute_subtotals', store=True)

    # Lọc trong bảng tính giá
    estimate_type = fields.Selection(related='estimate_id.estimate_type', store=True, string='Estimate Type')
    partner_id = fields.Many2one(related='estimate_id.partner_id', store=True, string='Customer')
    date_estimate = fields.Date(related='estimate_id.date_estimate', store=True, string='Estimate Date')

    product_id = fields.Many2one('product.product', string='Created Product', copy=False, readonly=True)
    bom_id = fields.Many2one('mrp.bom', string='Created BoM', copy=False, readonly=True)

    @api.model
    def _default_operation_ids(self):
        """Dòng mới tạo trên form có sẵn tất cả khu vực chọn được, không dùng khu vực nào thì người dùng tự xóa.
        Chỉ áp dụng khi view truyền context estimate_default_operations, dòng tạo bằng code giữ nguyên."""
        if not self.env.context.get('estimate_default_operations'):
            return []
        Workcenter = self.env['mrp.workcenter'].sudo()
        workcenters = Workcenter.search(Workcenter._get_estimate_workcenter_domain(), order='sequence, id')
        if not workcenters:
            return []
        mrp_company = self.env['sale.estimate']._get_mrp_company()
        mrp_workcenters = Workcenter.search(
            [('company_id', '=', mrp_company.id), ('code', 'in', workcenters.mapped('code'))])
        estimate_times = {workcenter.code: workcenter.estimate_time for workcenter in mrp_workcenters}
        commands = []
        for index, workcenter in enumerate(workcenters, start=1):
            vals = {'sequence': index * 10, 'workcenter_id': workcenter.id, 'name': workcenter.name}
            # Thời lượng mặc định giống onchange của hoạt động
            estimate_time = estimate_times.get(workcenter.code) or workcenter.estimate_time
            if estimate_time:
                vals['time_cycle_manual'] = estimate_time
            commands.append(fields.Command.create(vals))
        return commands

    @api.depends('bom_line_ids.subtotal', 'operation_ids.subtotal', 'extra_cost')
    def _compute_cost(self):
        for line in self:
            line.material_cost = sum(line.bom_line_ids.mapped('subtotal'))
            line.operation_cost = sum(line.operation_ids.mapped('subtotal'))
            line.cost_unit = line.material_cost + line.operation_cost + line.extra_cost

    @api.depends('cost_unit', 'purchase_markup_rate')
    def _compute_purchase_price(self):
        for line in self:
            price = line.cost_unit * (1 + line.purchase_markup_rate)
            line.purchase_price = line.currency_id.round(price) if line.currency_id else price

    @api.depends('cost_unit', 'studio_rate', 'profit_rate_lv1', 'profit_rate_lv2',
                 'markup_lv1_1', 'markup_lv1_2', 'markup_lv1_3', 'markup_lv2_1', 'markup_lv2_2', 'markup_lv2_3')
    def _compute_price_levels(self):
        """Cột AH..AR của sheet bespoke."""
        for line in self:
            line.studio_cost = line.cost_unit * line.studio_rate
            base = line.cost_unit + line.studio_cost
            line.profit_lv1 = base * line.profit_rate_lv1
            line.profit_lv2 = base * line.profit_rate_lv2
            line.total_cost_lv1 = base + line.profit_lv1
            line.total_cost_lv2 = base + line.profit_lv2
            for level in ('lv1', 'lv2'):
                for option in ('1', '2', '3'):
                    line[f'price_{level}_{option}'] = line[f'total_cost_{level}'] * line[f'markup_{level}_{option}']

    @api.depends('packaging_garment_bag', 'packaging_price_tag', 'packaging_box')
    def _compute_packaging_total(self):
        for line in self:
            line.packaging_total = line.packaging_garment_bag + line.packaging_price_tag + line.packaging_box

    @api.depends('price_level', 'price_option', 'price_lv1_1', 'price_lv1_2', 'price_lv1_3',
                 'price_lv2_1', 'price_lv2_2', 'price_lv2_3')
    def _compute_suggested_price(self):
        for line in self:
            level, option = line.price_level or 'lv2', line.price_option or '1'
            line.suggested_price = line[f'price_{level}_{option}']

    @api.depends('price_level', 'price_option', 'markup_lv1_1', 'markup_lv1_2', 'markup_lv1_3',
                 'markup_lv2_1', 'markup_lv2_2', 'markup_lv2_3')
    def _compute_price_factor_label(self):
        for line in self:
            factor = line[f'markup_{line.price_level or "lv2"}_{line.price_option or "1"}']
            line.price_factor_label = '× %s' % ('%g' % factor).replace('.', ',')

    def _round_price(self, amount):
        self.ensure_one()
        if self.price_rounding > 0:
            return float_round(amount, precision_rounding=self.price_rounding)
        return self.currency_id.round(amount) if self.currency_id else amount

    @api.depends('suggested_price', 'price_rounding')
    def _compute_price_unit(self):
        """Cột AV: giá đề xuất làm tròn (Excel: 10.506 -> 10.500)."""
        for line in self:
            line.price_unit = line._round_price(line.suggested_price)

    @api.depends('price_unit', 'suggested_price', 'price_rounding')
    def _compute_price_manual(self):
        for line in self:
            rounding = line.currency_id.rounding if line.currency_id else 0.01
            line.price_manual = float_compare(
                line.price_unit, line._round_price(line.suggested_price), precision_rounding=rounding) != 0

    @api.depends('price_unit', 'total_cost_lv2', 'showroom_factor_1', 'showroom_factor_2', 'showroom_factor_3')
    def _compute_showroom_markup(self):
        for line in self:
            line.showroom_markup_1 = line.price_unit * line.showroom_factor_1
            line.showroom_markup_2 = line.showroom_markup_1 * line.showroom_factor_2
            line.showroom_markup_3 = line.total_cost_lv2 * line.showroom_factor_3

    @api.depends('showroom_markup_3', 'price_rounding')
    def _compute_rrp_showroom(self):
        for line in self:
            line.rrp_showroom = line._round_price(line.showroom_markup_3)

    @api.depends('rrp_showroom', 'wsp_rate', 'ecom_rate', 'wsp2_rate', 'total_cost_lv1', 'price_unit')
    def _compute_channel_prices(self):
        def ratio(value, base):
            return (value - base) / base if base else 0.0

        for line in self:
            line.wsp_price = line.rrp_showroom * line.wsp_rate
            line.ecom_price = line.rrp_showroom * line.ecom_rate
            line.wsp2_price = line.rrp_showroom * line.wsp2_rate
            line.profit_ecom_pct = ratio(line.ecom_price, line.total_cost_lv1)
            line.profit_wsp_pct = ratio(line.wsp_price, line.total_cost_lv1)
            line.compare_vn_pct = ratio(line.rrp_showroom, line.price_unit)

    @api.depends('price_unit', 'rrp_intl', 'rrp_showroom', 'wsp_price', 'ecom_price', 'wsp2_price',
                 'usd_currency_id', 'estimate_id.date_estimate', 'estimate_id.company_id')
    def _compute_usd(self):
        Estimate = self.env['sale.estimate']
        for line in self:
            company = line.estimate_id.company_id or self.env.company
            date = line.estimate_id.date_estimate
            for field in ('price_unit', 'rrp_intl', 'rrp_showroom', 'wsp_price', 'ecom_price', 'wsp2_price'):
                line[f'{field}_usd'] = Estimate._round_usd(
                    Estimate._convert_to_usd(line[field], company, line.usd_currency_id, date))

    @api.depends('product_qty', 'cost_unit', 'price_unit')
    def _compute_subtotals(self):
        for line in self:
            line.subtotal_cost = line.product_qty * line.cost_unit
            line.subtotal_price = line.product_qty * line.price_unit

    def action_open_estimate(self):
        """Bảng tính giá: bấm dòng mở phiếu cha."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Estimates'),
            'res_model': 'sale.estimate',
            'view_mode': 'form',
            'res_id': self.estimate_id.id,
            'context': {'default_estimate_type': self.estimate_type},
        }

    def _find_existing_product(self):
        """Sản phẩm dùng chung đã có cùng tên (tạo tay, import hoặc từ phiếu khác): dùng lại thay vì tạo trùng."""
        self.ensure_one()
        templates = self.env['product.template'].sudo().search([
            ('name', '=', self.name),
            ('company_id', '=', False),
        ])
        if len(templates) > 1:
            raise UserError(_('Several products are named %s. Please archive the duplicates before continuing.', self.name))
        return templates.product_variant_ids[:1]

    def _sync_product_variant(self):
        """Sản phẩm đã thêm biến thể (vd. import): chọn biến thể có giá trị thuộc tính trùng kích thước trên dòng;
        biến thể đang gắn bị lưu trữ thì chuyển sang biến thể đang dùng."""
        self.ensure_one()
        product = self.product_id.sudo()
        if not product:
            return
        variants = product.product_tmpl_id.product_variant_ids
        size = (self.product_size or '').strip().lower()
        matched = variants.filtered(lambda variant: size and size in [
            (value.name or '').strip().lower() for value in variant.product_template_attribute_value_ids])[:1]
        if matched:
            self.product_id = matched
        elif not product.active:
            # Sản phẩm trùng đã bị lưu trữ thì variants rỗng: bỏ liên kết để tìm lại sản phẩm cùng tên
            self.product_id = variants[:1]

    def _merge_into_product(self, duplicate, original, mrp_company):
        """Chuyển mọi tham chiếu từ sản phẩm trùng sang sản phẩm có trước, xoá BOM của bản trùng, tạo lại BOM."""
        self.ensure_one()
        variant = original.product_variant_ids[:1]
        # Các phiếu khác cũng đang trỏ vào bản trùng
        lines = self.sudo().search([('product_id', 'in', duplicate.with_context(active_test=False).product_variant_ids.ids)])
        lines.write({'product_id': variant.id, 'bom_id': False})
        for line in lines:
            line._sync_product_variant()
        boms = self.env['mrp.bom'].sudo().with_context(active_test=False).search([('product_tmpl_id', '=', duplicate.id)])
        try:
            with self.env.cr.savepoint():
                boms.unlink()
        except Exception:  # noqa: BLE001 - BOM đã dùng cho lệnh sản xuất thì chỉ lưu trữ
            boms.active = False
        items = self.env['product.pricelist.item'].sudo().search([('product_tmpl_id', '=', duplicate.id)])
        for item in items:
            if item.pricelist_id.item_ids.filtered(lambda other: other.product_tmpl_id == original):
                item.unlink()
            else:
                item.write({'product_tmpl_id': original.id, 'product_id': False})
        if mrp_company and self.bom_line_ids:
            self.with_company(self.estimate_id.company_id)._create_bom(mrp_company)

    def _create_or_update_product(self, mrp_company):
        """Tạo sản phẩm dùng chung 2 công ty. Sudo vì nhân viên bán hàng không có quyền tạo sản phẩm."""
        self.ensure_one()
        estimate = self.estimate_id
        product_vals = {
            'name': self.name,
            'categ_id': self.categ_id.id,
            'list_price': self.price_unit,
            'code_fabric': self.code_fabric.id,
            'note': self.note,
            'route_ids': [fields.Command.set(estimate.company_id.sudo().estimate_route_ids.ids)],
        }
        if self.image_1920:
            product_vals['image_1920'] = self.image_1920
        self._sync_product_variant()
        if not self.product_id:
            self.product_id = self._find_existing_product()
            self._sync_product_variant()
        if self.product_id:
            product = self.product_id.sudo()
            # Sản phẩm đã có (có thể đã thêm biến thể, đổi đơn vị qua import) giữ đơn vị của sản phẩm
            product.product_tmpl_id.write(product_vals)
            product.seller_ids.filtered(lambda seller: seller.company_id == estimate.company_id).unlink()
        else:
            product = self.env['product.product'].sudo().create({
                **product_vals,
                'uom_id': self.uom_id.id,
                'type': 'consu',
                'is_storable': True,
                'sale_ok': True,
                'purchase_ok': True,
                'company_id': False,
            })
            self.product_id = product
        variants = product.product_tmpl_id.product_variant_ids
        # code_fabric/note khai báo riêng trên product.product nên phải ghi cả template và từng biến thể
        product.product_tmpl_id.write({'code_fabric': self.code_fabric.id, 'note': self.note})
        variants.write({'code_fabric': self.code_fabric.id, 'note': self.note})
        if mrp_company:
            product.write({'seller_ids': [fields.Command.create({
                'partner_id': mrp_company.partner_id.id,
                'company_id': estimate.company_id.id,
                'currency_id': self.currency_id.id,
                'price': self.purchase_price,
                'min_qty': 0,
            })]})
        for company in estimate.company_id | mrp_company:
            variants.with_company(company).standard_price = self.currency_id._convert(
                self.cost_unit, company.currency_id, company, estimate.date_estimate)

    @api.model
    def _round_pricelist_price(self, amount, currency):
        """USD làm tròn đến hàng đơn vị, VND làm tròn đến hàng nghìn."""
        rounding = {'USD': 1.0, 'VND': 1000.0}.get(currency.name)
        if rounding:
            return float_round(amount, precision_rounding=rounding)
        return currency.round(amount)

    def _push_pricelist_price(self, pricelist_type, amount):
        """Ghi giá cố định của sản phẩm vào bảng giá theo loại. Thiếu bảng giá/tỷ giá thì bỏ qua và ghi chú lên phiếu."""
        self.ensure_one()
        estimate = self.estimate_id
        company = estimate.company_id
        if not amount or not self.product_id:
            return
        Pricelist = self.env['product.pricelist'].sudo()
        pricelist = Pricelist.search([
            ('pricelist_type', '=', pricelist_type),
            ('company_id', '=', company.id),
        ], limit=1) or Pricelist.search([
            ('pricelist_type', '=', pricelist_type),
            ('company_id', '=', False),
        ], limit=1)
        if not pricelist:
            estimate.message_post(body=_('No %(type)s pricelist found, price of %(product)s was not pushed.',
                                         type=pricelist_type.capitalize(), product=self.name))
            return
        price = self.env['sale.estimate']._convert_to_usd(
            amount, company, pricelist.currency_id, estimate.date_estimate)
        if not price:
            estimate.message_post(body=_('Currency %(currency)s has no exchange rate, price of %(product)s was not pushed to pricelist %(pricelist)s.',
                                         currency=pricelist.currency_id.name, product=self.name, pricelist=pricelist.name))
            return
        price = self._round_pricelist_price(price, pricelist.currency_id)
        template = self.product_id.product_tmpl_id
        item = pricelist.item_ids.filtered(
            lambda item: item.applied_on == '1_product' and item.product_tmpl_id == template
            and item.min_quantity <= 1 and not item.date_start and not item.date_end)[:1]
        if item:
            item.write({'compute_price': 'fixed', 'fixed_price': price})
        else:
            self.env['product.pricelist.item'].sudo().create({
                'pricelist_id': pricelist.id,
                'applied_on': '1_product',
                'product_tmpl_id': template.id,
                'compute_price': 'fixed',
                'fixed_price': price,
                'min_quantity': 1,
            })

    def _check_mrp_workcenters(self, mrp_company):
        operations_without_link = self.operation_ids.filtered(
            lambda operation: not operation._get_mrp_workcenter(mrp_company))
        if operations_without_link:
            raise UserError(_('The following work centers have no work center with the same code in the manufacturing company: %s',
                              ', '.join(operations_without_link.workcenter_id.sudo().mapped('name'))))

    def _create_bom(self, mrp_company):
        self.ensure_one()
        # Sản phẩm chỉ giữ một BOM đang dùng: lưu trữ BOM cũ (kể cả BOM tạo từ phiếu tính giá khác)
        old_boms = self.bom_id.sudo() | self.env['mrp.bom'].sudo().search([
            ('product_tmpl_id', '=', self.product_id.product_tmpl_id.id),
            ('company_id', '=', mrp_company.id),
        ])
        old_boms.active = False
        # BOM gắn với template (không chọn biến thể) nên dùng cho mọi biến thể; điểm kiểm tra cũng áp cho mọi biến thể
        products = self.product_id.product_tmpl_id.product_variant_ids
        picking_types = self.env['stock.picking.type'].sudo().search(
            [('code', '=', 'mrp_operation'), ('company_id', '=', mrp_company.id)])
        self.bom_id = self.env['mrp.bom'].sudo().with_company(mrp_company).create({
            'product_tmpl_id': self.product_id.product_tmpl_id.id,
            'product_qty': 1,
            'product_uom_id': self.product_id.uom_id.id,
            'type': 'normal',
            'company_id': mrp_company.id,
            'code': self.estimate_id.name,
            'bom_line_ids': [fields.Command.create({
                'product_id': bom_line.product_id.id,
                'product_qty': bom_line.product_qty,
                'product_uom_id': bom_line.product_uom_id.id,
            }) for bom_line in self.bom_line_ids],
            'operation_ids': [fields.Command.create({
                'name': operation.name,
                'workcenter_id': operation._get_mrp_workcenter(mrp_company).id,
                'sequence': operation.sequence,
                'cost_mode': operation.cost_mode,
                'time_mode': operation.time_mode,
                'time_mode_batch': operation.time_mode_batch,
                'time_cycle_manual': operation.time_cycle_manual,
                'employee_ratio': operation.employee_ratio,
                'quality_point_ids': [fields.Command.create(instruction._prepare_quality_point_vals(products, picking_types))
                                      for instruction in operation.instruction_ids],
            }) for operation in self.operation_ids],
        })

    def _prepare_sale_line_vals(self):
        self.ensure_one()
        product = self.product_id
        return {
            'product_id': product.id,
            'name': product.display_name,
            'product_uom_qty': self.product_qty,
            'product_uom_id': product.uom_id.id,
            'price_unit': self.price_unit,
            'default_code': product.default_code,
            'image_128': product.image_128,
            'product_size': self.product_size,
            'note': self.note,
            'code_fabric': self.code_fabric.id,
            'product_pattern_id': self.product_pattern_id.id,
            'product_pattern_image': self.product_pattern_id.image_128,
            'note_pattern': self.note_pattern,
        }


class SaleEstimateOperation(models.Model):
    _name = 'sale.estimate.operation'
    _description = 'Estimate Operation'
    _order = 'estimate_line_id, sequence, id'

    estimate_line_id = fields.Many2one(
        'sale.estimate.line', string='Estimate Line', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    currency_id = fields.Many2one(related='estimate_line_id.currency_id')
    workcenter_id = fields.Many2one('mrp.workcenter', string='Work Center', required=True)
    name = fields.Char(
        string='Operation', required=True, compute='_compute_name', store=True, readonly=False, precompute=True)
    company_id = fields.Many2one(related='estimate_line_id.company_id')
    cost_mode = fields.Selection([
        ('actual', 'Actual Time'),
        ('estimated', 'Theoretical Time'),
    ], string='Cost Based On', default='actual', required=True,
        help='Copied to the BoM operation, used when computing the actual production cost.')
    time_mode = fields.Selection([
        ('manual', 'Fixed'),
        ('auto', 'Computed'),
    ], string='Duration Computation', default='manual', required=True,
        help='Copied to the BoM operation. The estimate always uses the Default Duration.')
    time_mode_batch = fields.Integer(string='Based On', default=10)
    time_cycle_manual = fields.Float(string='Duration per Unit (minutes)', default=60)
    employee_ratio = fields.Float(
        string='Employee Capacity', default=1, help='Number of employees needed to complete the operation.')
    employee_costs_hour = fields.Monetary(
        string='Employee Cost per Hour', compute='_compute_costs_hour', store=True, readonly=False,
        help='Taken from the work center with the same code in the manufacturing company, for 1 employee, can be changed to the expected price.')
    instruction_ids = fields.One2many('sale.estimate.instruction', 'operation_id', string='Instructions', copy=True)
    costs_hour = fields.Monetary(
        string='Cost per Hour', compute='_compute_costs_hour', store=True, readonly=False,
        help='Taken from the work center with the same code in the manufacturing company, can be changed to the expected price.')
    subtotal = fields.Monetary(string='Subtotal', compute='_compute_subtotal', store=True)

    @api.depends('workcenter_id')
    def _compute_name(self):
        for operation in self:
            operation.name = operation.name or operation.workcenter_id.sudo().name

    def _get_mrp_workcenter(self, mrp_company):
        """Khu vực của công ty sản xuất có cùng mã với khu vực chọn trên phiếu."""
        self.ensure_one()
        code = self.workcenter_id.sudo().code
        if not code:
            return self.env['mrp.workcenter'].sudo()
        return self.env['mrp.workcenter'].sudo().search(
            [('company_id', '=', mrp_company.id), ('code', '=', code)], limit=1)

    @api.depends('workcenter_id')
    def _compute_costs_hour(self):
        mrp_company = self.env['sale.estimate']._get_mrp_company()
        for operation in self:
            workcenter = operation._get_mrp_workcenter(mrp_company)
            if not workcenter:
                operation.costs_hour = 0
                operation.employee_costs_hour = 0
                continue
            currency = operation.currency_id or workcenter.currency_id
            date = operation.estimate_line_id.estimate_id.date_estimate or fields.Date.context_today(self)
            operation.costs_hour = workcenter.currency_id._convert(
                workcenter.costs_hour, currency, workcenter.company_id, date)
            operation.employee_costs_hour = workcenter.currency_id._convert(
                workcenter.employee_costs_hour, currency, workcenter.company_id, date)

    @api.onchange('workcenter_id')
    def _onchange_workcenter_id_estimate_time(self):
        """Thời lượng mặc định lấy theo Thời gian dự kiến của khu vực cùng mã ở công ty sản xuất
        (giống chi phí theo giờ), không có thì lấy khu vực đang chọn. Cả hai bằng 0 thì giữ nguyên."""
        mrp_company = self.env['sale.estimate']._get_mrp_company()
        for operation in self.filtered('workcenter_id'):
            estimate_time = (operation._get_mrp_workcenter(mrp_company).estimate_time
                             or operation.workcenter_id.sudo().estimate_time)
            if estimate_time:
                operation.time_cycle_manual = estimate_time

    @api.depends('time_cycle_manual', 'costs_hour', 'employee_costs_hour', 'employee_ratio')
    def _compute_subtotal(self):
        """Cùng công thức với chi phí hoạt động của BOM trong mrp_workorder."""
        for operation in self:
            operation.subtotal = operation.time_cycle_manual / 60 * (
                operation.costs_hour + operation.employee_costs_hour * (operation.employee_ratio or 1))


class SaleEstimateInstruction(models.Model):
    _name = 'sale.estimate.instruction'
    _description = 'Estimate Operation Instruction'
    _order = 'operation_id, sequence, id'

    operation_id = fields.Many2one(
        'sale.estimate.operation', string='Operation', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    title = fields.Char(string='Title', required=True)
    # Nhân viên bán hàng không có quyền đọc quality.point.test_type nên dùng selection theo technical_name
    test_type = fields.Selection([
        ('instructions', 'Instructions'),
        ('picture', 'Take a Picture'),
    ], string='Type', default='instructions', required=True)
    note = fields.Html(string='Content')

    def _prepare_quality_point_vals(self, products, picking_types):
        self.ensure_one()
        test_type = self.env['quality.point.test_type'].sudo().search([('technical_name', '=', self.test_type)], limit=1)
        return {
            'title': self.title,
            'sequence': self.sequence,
            'test_type_id': test_type.id,
            'note': self.note,
            'product_ids': [fields.Command.set(products.ids)],
            'picking_type_ids': [fields.Command.set(picking_types.ids)],
        }


class SaleEstimateBomLine(models.Model):
    _name = 'sale.estimate.bom.line'
    _description = 'Estimate Bill of Materials Line'
    _order = 'estimate_line_id, sequence, id'

    estimate_line_id = fields.Many2one(
        'sale.estimate.line', string='Estimate Line', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    currency_id = fields.Many2one(related='estimate_line_id.currency_id')
    # Chỉ NVL dùng chung: BOM nằm ở công ty sản xuất nên không chọn được NVL riêng của công ty thương mại
    product_id = fields.Many2one(
        'product.product', string='Material', required=True,
        domain=[('type', '=', 'consu'), ('company_id', '=', False)])
    product_qty = fields.Float(string='Quantity per Unit', required=True, default=1, digits='Product Unit')
    product_uom_id = fields.Many2one(
        'uom.uom', string='Unit', required=True,
        compute='_compute_product_uom_id', store=True, readonly=False, precompute=True)
    cost_unit = fields.Monetary(
        string='Material Unit Cost', compute='_compute_cost_unit', store=True, readonly=False,
        help='Taken from the cost in the manufacturing company, can be changed to the expected price.')
    subtotal = fields.Monetary(string='Subtotal', compute='_compute_subtotal', store=True)

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for line in self:
            line.product_uom_id = line.product_id.uom_id

    @api.depends('product_id', 'product_uom_id')
    def _compute_cost_unit(self):
        mrp_company = self.env['sale.estimate']._get_mrp_company()
        for line in self:
            if not line.product_id or not line.product_uom_id:
                line.cost_unit = 0
                continue
            estimate = line.estimate_line_id.estimate_id
            # Ưu tiên giá vốn ở công ty sản xuất; standard_price lưu theo công ty nên nếu bên đó
            # chưa có giá (= 0) thì lấy giá vốn của công ty trên phiếu, rồi đến công ty hiện tại
            cost_company = mrp_company or estimate.company_id or self.env.company
            product = line.product_id.sudo().with_company(cost_company)
            for company in (estimate.company_id, self.env.company):
                if product.standard_price or not company or company == cost_company:
                    continue
                cost_company = company
                product = line.product_id.sudo().with_company(cost_company)
            cost = product.uom_id._compute_price(product.standard_price, line.product_uom_id)
            line.cost_unit = cost_company.currency_id._convert(
                cost, line.currency_id or cost_company.currency_id, cost_company,
                estimate.date_estimate or fields.Date.context_today(self))

    @api.depends('product_qty', 'cost_unit')
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.product_qty * line.cost_unit
