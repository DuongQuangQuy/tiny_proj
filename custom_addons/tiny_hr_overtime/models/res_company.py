from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    overtime_max_hours_day = fields.Float(
        string="Max Overtime Hours per Day", default=4.0,
        help="Maximum overtime hours of an employee in one day. 0 means no limit.")
    overtime_max_hours_month = fields.Float(
        string="Max Overtime Hours per Month", default=40.0,
        help="Maximum overtime hours of an employee in one month. 0 means no limit.")
    overtime_request_days_after = fields.Integer(
        string="Late Overtime Request (days)", default=3,
        help="Number of days after the overtime date during which employees can still request it on the portal.")
