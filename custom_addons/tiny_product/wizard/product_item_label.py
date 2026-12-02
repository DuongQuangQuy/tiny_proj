import base64
import functools

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import file_open, float_is_zero, formatLang

LABEL_FONT_PATH = 'tiny_product/static/fonts/BarlowSemiCondensed-Regular.ttf'


@functools.lru_cache(maxsize=1)
def _label_font_face():
    """@font-face nhúng thẳng font vào tem (data URI): wkhtmltopdf không cần tải font qua mạng."""
    with file_open(LABEL_FONT_PATH, 'rb') as font:
        data = base64.b64encode(font.read()).decode()
    return Markup("@font-face{font-family:'Barlow Semi Condensed';"
                  "src:url(data:font/ttf;base64,%s) format('truetype');}" % data)


class ProductItemLabel(models.TransientModel):
    """Popup in tem item: chọn bảng giá quyết định giá in và số tem cho từng sản phẩm."""
    _name = 'tiny.product.item.label'
    _description = 'Print Product Item Labels'

    def _default_pricelist(self):
        return self.env['product.pricelist'].search(
            [('company_id', 'in', (False, self.env.company.id))], limit=1)

    pricelist_id = fields.Many2one('product.pricelist', string='Pricelist', required=True,
                                   default=_default_pricelist)
    line_ids = fields.One2many('tiny.product.item.label.line', 'wizard_id', string='Products')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'line_ids' in fields_list and not res.get('line_ids'):
            # Mở từ form hoặc list sản phẩm: mỗi sản phẩm được chọn một dòng, mặc định 1 tem
            products = self.env['product.product'].browse(self.env.context.get('default_product_ids') or [])
            res['line_ids'] = [fields.Command.create({'product_id': product.id, 'quantity': 1, 'labels_per_row': '1'})
                               for product in products]
        return res

    def _get_label_font_face(self):
        return _label_font_face()

    def _get_label_rows(self):
        """Tem (mỗi dòng lặp theo số lượng) chia thành hàng, mỗi hàng là một trang 72x22mm.

        Dòng 2 tem/hàng: các tem liên tiếp ghép cặp như cuộn giấy 2 hàng.
        Dòng 1 tem/hàng: mỗi tem một hàng riêng, phóng to cho đủ khổ.
        """
        rows, pending = [], []
        for line in self.line_ids.filtered(lambda l: l.quantity > 0):
            if line.labels_per_row == '1':
                if pending:
                    rows.append(pending)
                    pending = []
                rows.extend([line] for _i in range(line.quantity))
                continue
            for _i in range(line.quantity):
                pending.append(line)
                if len(pending) == 2:
                    rows.append(pending)
                    pending = []
        if pending:
            rows.append(pending)
        return rows

    def action_print(self):
        self.ensure_one()
        self.line_ids.filtered(lambda line: line.quantity <= 0).unlink()
        if not self.line_ids:
            raise UserError(_('Please add at least one product with a label quantity greater than 0.'))
        return self.env.ref('tiny_product.action_report_product_item_label').report_action(self, config=False)


class ProductItemLabelLine(models.TransientModel):
    _name = 'tiny.product.item.label.line'
    _description = 'Print Product Item Label Line'

    wizard_id = fields.Many2one('tiny.product.item.label', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Product', required=True)
    quantity = fields.Integer(string='Labels', default=1, help='Number of labels to print for this product.')
    labels_per_row = fields.Selection(
        [('2', '2 per row'), ('1', '1 per row (full width)')], string='Labels per Row',
        required=True, default='1',
        help='2: two labels side by side as on the 2-row roll. 1: one enlarged label filling the whole row.')

    def _get_label_size(self):
        """Dòng thuộc tính của biến thể, ví dụ 'Size 12'."""
        self.ensure_one()
        return ', '.join('%s %s' % (value.attribute_id.name, value.name)
                         for value in self.product_id.product_template_attribute_value_ids)

    def _get_label_barcode(self):
        self.ensure_one()
        return self.product_id.barcode or self.product_id.default_code or ''

    def _get_label_price(self):
        """Giá theo bảng giá đã chọn, ví dụ '975 USD'; số chẵn thì bỏ phần thập phân."""
        self.ensure_one()
        pricelist = self.wizard_id.pricelist_id
        currency = pricelist.currency_id or self.product_id.currency_id
        price = pricelist._get_product_price(self.product_id, 1.0, currency=currency)
        digits = 0 if float_is_zero(price % 1, precision_digits=currency.decimal_places) else currency.decimal_places
        return '%s %s' % (formatLang(self.env, price, digits=digits), currency.name)
