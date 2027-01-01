from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMrpPatternFlow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.workcenter_pattern = cls.env['mrp.workcenter'].create({
            'name': 'Rập test', 'code': 'TEST_RAP', 'is_pattern': True})
        cls.workcenter_sewing = cls.env['mrp.workcenter'].create({'name': 'May test', 'code': 'TEST_MAY'})
        cls.product = cls.env['product.product'].create({'name': 'Áo test', 'is_storable': True})
        cls.component = cls.env['product.product'].create({'name': 'Vải test', 'is_storable': True})

    def _create_production(self, operations):
        """Tạo MO nháp từ BOM có các công đoạn operations = [(tên, khu vực), ...]."""
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': self.product.product_tmpl_id.id,
            'product_qty': 1,
            'bom_line_ids': [(0, 0, {'product_id': self.component.id, 'product_qty': 1})],
            'operation_ids': [(0, 0, {
                'name': name,
                'workcenter_id': workcenter.id,
                'sequence': index,
            }) for index, (name, workcenter) in enumerate(operations)],
        })
        return self.env['mrp.production'].create({
            'product_id': self.product.id,
            'product_qty': 1,
            'bom_id': bom.id,
        })

    def _workorder(self, production, name):
        return production.workorder_ids.filtered(lambda wo: wo.name == name)

    def test_01_pattern_operation_flow(self):
        production = self._create_production([('Cắt rập', self.workcenter_pattern), ('May', self.workcenter_sewing)])
        production.action_confirm()
        pattern_wo = self._workorder(production, 'Cắt rập')
        sewing_wo = self._workorder(production, 'May')

        self.assertFalse(production._get_children(), 'Rập là công đoạn, không được sinh MO con')
        self.assertFalse(production.is_mrp_pattern)
        self.assertTrue(pattern_wo.operation_id.is_pattern, 'Công đoạn lấy cờ rập từ khu vực sản xuất')
        self.assertTrue(pattern_wo.is_pattern)
        self.assertFalse(sewing_wo.is_pattern)
        self.assertTrue(production.has_pattern_workorder)
        self.assertTrue(production.need_pattern_confirm)
        self.assertFalse(production.pattern_workorders_done)

        # Rập chưa xong: May bị chặn, chưa xác nhận NVL rập và kho được
        with self.assertRaisesRegex(UserError, 'pattern work order is not finished yet'):
            sewing_wo.button_start(bypass=True)
        with self.assertRaisesRegex(UserError, 'pattern work order is not finished yet'):
            production.action_confirm_pattern()
        with self.assertRaisesRegex(UserError, 'pattern and material quantities'):
            production.action_confirm_stock()

        pattern_wo.button_start(bypass=True)
        self.assertEqual(production.state, 'progress')
        pattern_wo.button_finish()
        self.assertEqual(pattern_wo.state, 'done')
        self.assertTrue(production.pattern_workorders_done)

        # Rập xong nhưng chưa xác nhận NVL rập
        with self.assertRaisesRegex(UserError, 'material quantities after pattern-making have not been confirmed'):
            sewing_wo.button_start(bypass=True)
        with self.assertRaisesRegex(UserError, 'pattern and material quantities'):
            production.action_confirm_stock()

        production.action_confirm_pattern()
        self.assertEqual(production.state_pattern, 'confirmed')

        # Đã xác nhận NVL rập nhưng kho chưa xác nhận
        with self.assertRaisesRegex(UserError, 'warehouse has not confirmed yet'):
            sewing_wo.button_start(bypass=True)

        production.action_confirm_stock()
        self.assertEqual(production.state_stock, 'confirmed')
        self.assertFalse(sewing_wo._get_flow_block_reason())
        sewing_wo.button_start(bypass=True)
        self.assertEqual(sewing_wo.state, 'progress')

    def test_02_without_pattern_operation(self):
        production = self._create_production([('May', self.workcenter_sewing)])

        # MO còn nháp thì kho chưa được xác nhận
        with self.assertRaisesRegex(UserError, 'is not confirmed'):
            production.action_confirm_stock()

        production.action_confirm()
        sewing_wo = self._workorder(production, 'May')

        self.assertFalse(production.has_pattern_workorder)
        self.assertFalse(production.need_pattern_confirm)
        self.assertTrue(production.pattern_workorders_done)

        with self.assertRaisesRegex(UserError, 'warehouse has not confirmed yet'):
            sewing_wo.button_start(bypass=True)

        production.action_confirm_stock()
        self.assertEqual(production.state_stock, 'confirmed')
        self.assertEqual(production.state_pattern, 'draft', 'Lệnh không có rập thì bỏ qua bước xác nhận NVL rập')
        sewing_wo.button_start(bypass=True)
        self.assertEqual(sewing_wo.state, 'progress')

    def test_03_manual_operators_kept_when_saving_planned_order(self):
        """Lệnh đã chạy, công đoạn sau chưa có lịch: lưu lệnh thì core tự lên lịch, không được trả lại nhân viên mặc định."""
        users = self.env['res.users'].create([
            {'name': f'Operator {i}', 'login': f'operator_keep_{i}'} for i in range(3)])
        self.workcenter_sewing.user_mrp_ids = users
        other_workcenter = self.env['mrp.workcenter'].create({
            'name': 'Vẽ test', 'code': 'TEST_VE', 'user_mrp_ids': [(6, 0, users[2].ids)]})
        production = self._create_production([('Cắt rập', self.workcenter_pattern), ('May', self.workcenter_sewing)])
        production.action_confirm()
        pattern_wo = self._workorder(production, 'Cắt rập')
        sewing_wo = self._workorder(production, 'May')
        self.assertEqual(sewing_wo.user_mrp_ids, users, 'Mặc định lấy theo khu vực')
        pattern_wo.button_start(bypass=True)
        pattern_wo.button_finish()
        self.assertTrue(production.is_planned)
        self.assertFalse(sewing_wo.leave_id)

        production.write({'workorder_ids': [(1, sewing_wo.id, {
            'user_mrp_ids': [(3, users[0].id), (3, users[1].id)], 'is_pattern': True})]})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertTrue(sewing_wo.leave_id, 'Core đã tự lên lịch công đoạn khi lưu')
        self.assertEqual(sewing_wo.user_mrp_ids, users[2])
        self.assertTrue(sewing_wo.is_pattern)

        # Đổi sang khu vực khác thật thì vẫn lấy nhân viên của khu vực mới
        sewing_wo.user_mrp_ids = users[0]
        sewing_wo.workcenter_id = other_workcenter
        self.assertEqual(sewing_wo.user_mrp_ids, users[2])
