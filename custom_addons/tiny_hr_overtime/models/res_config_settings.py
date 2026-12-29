from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    overtime_max_hours_day = fields.Float(related='company_id.overtime_max_hours_day', readonly=False)
    overtime_max_hours_month = fields.Float(related='company_id.overtime_max_hours_month', readonly=False)
    overtime_request_days_after = fields.Integer(related='company_id.overtime_request_days_after', readonly=False)
