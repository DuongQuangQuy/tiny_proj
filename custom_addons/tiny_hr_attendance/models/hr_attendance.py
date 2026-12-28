from odoo import fields, models


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    in_mode = fields.Selection(selection_add=[('portal', "Portal")], ondelete={'portal': 'set default'})
    out_mode = fields.Selection(selection_add=[('portal', "Portal")], ondelete={'portal': 'set default'})
    in_attendance_location_id = fields.Many2one('tiny.attendance.location', string="Check In Location",
                                                readonly=True, ondelete='restrict')
    in_distance = fields.Integer(string="Check In Distance (m)", readonly=True, aggregator=None)
    in_accuracy = fields.Integer(string="Check In GPS Error (m)", readonly=True, aggregator=None)
    out_attendance_location_id = fields.Many2one('tiny.attendance.location', string="Check Out Location",
                                                 readonly=True, ondelete='restrict')
    out_distance = fields.Integer(string="Check Out Distance (m)", readonly=True, aggregator=None)
    out_accuracy = fields.Integer(string="Check Out GPS Error (m)", readonly=True, aggregator=None)
