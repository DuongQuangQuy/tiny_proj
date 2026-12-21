from odoo.tests import TransactionCase, tagged

from .test_sale_estimate import TestSaleEstimate


@tagged('post_install', '-at_install')
class TestProductionCustomerCode(TransactionCase):
    """Tên đầy đủ của lệnh sản xuất có mã KH sau tên khách."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        TestSaleEstimate._setup_estimate_data.__func__(cls)

    def _create_production(self):
        estimate = TestSaleEstimate._create_estimate(self)
        estimate.action_create_sale_order()
        order = estimate.sudo().sale_order_id
        order.with_company(self.service_company).action_confirm()
        production = self.env['mrp.production'].sudo().search([
            ('product_id', '=', order.order_line.product_id.id)])
        self.assertEqual(len(production), 1)
        return production, '%s/%s Khach le' % (production.name, order.name)

    def _render(self, production):
        return self.env['ir.actions.report']._render_qweb_html(
            'tiny_sale_mrp.report_production_order_a5', production.ids)[0].decode()

    def test_01_code_after_customer_name(self):
        self.customer.code = 'L-26-9001'
        production, base_name = self._create_production()
        self.assertEqual(production.full_name, base_name + ' (L-26-9001)')
        self.assertIn(production, production.search([('full_name', 'ilike', 'L-26-9001')]))
        html = self._render(production)
        self.assertIn('<span>Khach le</span>', html)
        self.assertIn('<span>(L-26-9001)</span>', html)

    def test_02_code_assigned_later(self):
        self.customer.code = False
        production, base_name = self._create_production()
        self.assertEqual(production.full_name, base_name)
        self.assertIn('<span>Khach le</span>', self._render(production))
        self.customer.code = 'L-26-9002'
        self.assertEqual(production.full_name, base_name + ' (L-26-9002)')

    def test_03_contact_uses_company_code(self):
        self.customer.code = False
        company = self.env['res.partner'].create({'name': 'Cong ty me', 'is_company': True})
        self.customer.parent_id = company
        production, base_name = self._create_production()
        company.code = 'M-26-9003'
        self.assertEqual(production.full_name, base_name + ' (M-26-9003)')
