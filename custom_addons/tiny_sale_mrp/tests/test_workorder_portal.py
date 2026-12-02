from odoo.tests import HttpCase, tagged

from .test_sale_estimate import TestSaleEstimate


@tagged('post_install', '-at_install')
class TestWorkorderPortal(HttpCase):
    """Trang chi tiết lệnh công việc trên portal hiện thông tin dòng đơn bán."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        TestSaleEstimate._setup_estimate_data.__func__(cls)

    _create_estimate = TestSaleEstimate._create_estimate

    def test_portal_shows_sale_line(self):
        estimate = self._create_estimate()
        estimate.line_ids.write({'product_pattern_id': self.fabric.id, 'note_pattern': 'Theu hoa'})
        estimate.action_create_sale_order()
        estimate.sudo().sale_order_id.with_company(self.service_company).action_confirm()
        production = self.env['mrp.production'].sudo().search([
            ('product_id', '=', estimate.line_ids.product_id.id)])
        workorder = production.workorder_ids[:1]
        workorder.user_mrp_ids |= self.env.ref('base.user_admin')
        self.authenticate('admin', 'admin')
        response = self.url_open('/my/workorders/%s' % workorder.id)
        self.assertEqual(response.status_code, 200)
        self.assertIn('o_wo_sale_line', response.text)
        self.assertIn('2m x 1m', response.text)
        self.assertIn('Theu hoa', response.text)
        self.assertIn('Vai A', response.text)
