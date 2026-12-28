from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sync_delivery_receipt = fields.Boolean(
        string='Synchronize Deliveries to Receipts',
        help='When the manufacturing company validates a delivery, the receipt of the matching purchase order '
             'in this company is validated automatically with the same quantities.')
