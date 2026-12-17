import logging
from datetime import datetime
from pytz import timezone, UTC

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.date_utils import float_to_time

_logger = logging.getLogger(__name__)

# mrp_stock: phê duyệt mua hàng (tạo từ lệnh sản xuất)
# mrp_replenishment: phê duyệt bổ sung hàng (tạo từ trang Phiếu phê duyệt, không gắn lệnh sản xuất)
MRP_APPROVAL_TYPES = ('mrp_stock', 'mrp_replenishment')


class ApprovalCategory(models.Model):
    _inherit = "approval.category"

    approval_type = fields.Selection(
        selection_add=[
            ('mrp_stock', 'MRP Purchase Approval'),
            ('mrp_replenishment', 'MRP Replenishment Approval'),
        ],
        ondelete={'mrp_stock': "cascade", 'mrp_replenishment': "cascade"})

    @api.onchange('approval_type')
    def _onchange_approval_type(self):
        res = super()._onchange_approval_type()
        if self.approval_type in MRP_APPROVAL_TYPES:
            self.has_product = 'required'
            self.has_quantity = 'required'
            # self.has_location = 'required'
        return res