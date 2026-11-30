from odoo import api, fields, models


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    def onchange(self, values, field_names, fields_spec):
        # field_names rỗng = web client mở form BOM mới (lấy giá trị mặc định).
        # Chỉ lúc đó mới điền sẵn công đoạn, BOM tạo bằng code (vd. từ phiếu dự toán) giữ nguyên.
        if not field_names:
            self = self.with_context(tiny_bom_default_operations=True)
        return super().onchange(values, field_names, fields_spec)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if (self.env.context.get('tiny_bom_default_operations') and 'operation_ids' in fields_list
                and not res.get('operation_ids')):
            res['operation_ids'] = self._default_tiny_operation_ids(res.get('company_id'))
        return res

    @api.model
    def _default_tiny_operation_ids(self, company_id=False):
        """BOM mới có sẵn tất cả khu vực sản xuất của công ty, không dùng công đoạn nào thì người dùng tự xóa."""
        if not self.env.user.has_group('mrp.group_mrp_routings'):
            return []
        company_id = company_id or self.env.company.id
        workcenters = self.env['mrp.workcenter'].search(
            [('company_id', 'in', [False, company_id])], order='sequence, id')
        commands = []
        for index, workcenter in enumerate(workcenters, start=1):
            vals = {'sequence': index * 10, 'workcenter_id': workcenter.id, 'name': workcenter.name}
            # Thời lượng mặc định giống onchange khu vực của công đoạn
            if workcenter.estimate_time:
                vals['time_cycle_manual'] = workcenter.estimate_time
            commands.append(fields.Command.create(vals))
        return commands
