# -*- coding: utf-8 -*-
from odoo import fields, models


class MrpWorkorderPriority(models.Model):
    """Master mức ưu tiên của công đoạn: thứ tự nhỏ hơn = ưu tiên cao hơn (lên đầu portal)."""
    _name = 'mrp.workorder.priority'
    _description = 'Work Order Priority'
    _order = 'sequence, id'

    name = fields.Char(string='Name', required=True)
    sequence = fields.Integer(string='Sequence', default=10)
