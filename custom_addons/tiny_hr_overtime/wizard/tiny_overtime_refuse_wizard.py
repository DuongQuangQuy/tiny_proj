from odoo import fields, models


class TinyOvertimeRefuseWizard(models.TransientModel):
    _name = 'tiny.overtime.refuse.wizard'
    _description = "Refuse Overtime"

    request_ids = fields.Many2many('tiny.overtime.request', string="Overtime Requests", required=True)
    reason = fields.Char(string="Reason", required=True)

    def action_refuse(self):
        self.request_ids.filtered(lambda r: r.state == 'to_approve')._do_refuse(self.reason)
        return {'type': 'ir.actions.act_window_close'}
