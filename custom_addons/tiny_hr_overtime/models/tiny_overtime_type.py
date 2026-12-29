from odoo import fields, models


class TinyOvertimeType(models.Model):
    _name = 'tiny.overtime.type'
    _description = "Overtime Type"
    _order = 'sequence, id'

    name = fields.Char(string="Name", required=True, translate=True)
    code = fields.Char(
        string="Code", required=True,
        help="Stable code used to map overtime hours to payroll, e.g. OT_NORMAL.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string="Company", help="Leave empty to use it in all companies.")
    day_type = fields.Selection([
        ('workday', "Working day"),
        ('weekend', "Weekly day off"),
        ('holiday', "Public holiday"),
    ], string="Applies To",
        help="Requests on this kind of day get this type by default. Leave empty for types chosen by hand.")
    rate = fields.Float(string="Rate (%)", required=True, default=150.0, help="Overtime pay rate, 150 means 150%.")

    _code_company_uniq = models.UniqueIndex(
        '(code, COALESCE(company_id, 0))', "The overtime type code must be unique per company.")
    _rate_positive = models.Constraint('CHECK (rate > 0)', "The overtime rate must be positive.")

    def _compute_display_name(self):
        for overtime_type in self:
            overtime_type.display_name = '%s (%g%%)' % (overtime_type.name, overtime_type.rate)
