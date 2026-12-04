from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestPortalHistory(HttpCase):

    def setUp(self):
        super().setUp()
        groups = [self.env.ref('base.group_user').id, self.env.ref('mrp.group_mrp_user').id]
        self.worker = self.env['res.users'].create({
            'name': 'Thợ lịch sử', 'login': 'tiny_history_worker', 'password': 'tiny_history_worker',
            'group_ids': [(6, 0, groups)]})
        self.outsider = self.env['res.users'].create({
            'name': 'Thợ khác', 'login': 'tiny_history_outsider', 'password': 'tiny_history_outsider',
            'group_ids': [(6, 0, groups)]})
        workcenter = self.env['mrp.workcenter'].create({
            'name': 'May lịch sử', 'code': 'HIS_SEW', 'review_policy': 'none',
            'user_mrp_ids': [(6, 0, self.worker.ids)]})
        product = self.env['product.product'].create({'name': 'Túi lịch sử', 'is_storable': True})
        component = self.env['product.product'].create({'name': 'Vải lịch sử', 'is_storable': True})
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1,
            'bom_line_ids': [(0, 0, {'product_id': component.id, 'product_qty': 1})],
            'operation_ids': [(0, 0, {'name': 'May lịch sử', 'workcenter_id': workcenter.id})],
        })
        production = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1, 'bom_id': bom.id})
        production.action_confirm()
        production.action_confirm_stock()
        self.workorder = production.workorder_ids

    def test_01_history_list_and_detail(self):
        workorder = self.workorder
        workorder.button_start(bypass=True)
        end = fields.Datetime.now()
        vals = workorder._prepare_timeline_vals(0, end - timedelta(minutes=25), end)
        vals['user_mrp_id'] = self.worker.id
        self.env['mrp.workcenter.productivity'].create(vals)
        workorder.button_finish()
        self.assertEqual(workorder.state, 'done')

        self.authenticate('tiny_history_worker', 'tiny_history_worker')
        listing = self.url_open('/my/workorder-history')
        self.assertEqual(listing.status_code, 200)
        self.assertIn('May lịch sử', listing.text)
        self.assertIn(f'/my/workorder-history/{workorder.id}', listing.text)
        # Bộ lọc và tìm kiếm không lỗi
        self.assertEqual(self.url_open('/my/workorder-history?filterby=rework').status_code, 200)
        self.assertNotIn(f'/my/workorder-history/{workorder.id}',
                         self.url_open('/my/workorder-history?filterby=rework').text)
        self.assertIn(f'/my/workorder-history/{workorder.id}',
                      self.url_open('/my/workorder-history?search=Túi lịch sử').text)

        detail = self.url_open(f'/my/workorder-history/{workorder.id}')
        self.assertEqual(detail.status_code, 200)
        self.assertIn('Phiên làm việc của tôi', detail.text)
        self.assertIn('00:25', detail.text)

        home = self.url_open('/my/home')
        self.assertEqual(home.status_code, 200)

        # Người khác không xem được
        self.authenticate('tiny_history_outsider', 'tiny_history_outsider')
        self.assertEqual(self.url_open(f'/my/workorder-history/{workorder.id}').status_code, 404)
        self.assertNotIn(f'/my/workorder-history/{workorder.id}', self.url_open('/my/workorder-history').text)

    def test_02_history_send_image_after_done(self):
        """Công đoạn đã hoàn thành vẫn gửi ảnh sang công đoạn khác ngay trên trang lịch sử."""
        import io
        import re
        from PIL import Image

        workcenter = self.workorder.workcenter_id
        product = self.env['product.product'].create({'name': 'Túi ảnh lịch sử', 'is_storable': True})
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1,
            'operation_ids': [
                (0, 0, {'name': 'Cắt ảnh', 'workcenter_id': workcenter.id, 'sequence': 1}),
                (0, 0, {'name': 'May ảnh', 'workcenter_id': workcenter.id, 'sequence': 2}),
            ],
        })
        production = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1, 'bom_id': bom.id})
        production.action_confirm()
        production.action_confirm_stock()
        sender = production.workorder_ids.filtered(lambda wo: wo.name == 'Cắt ảnh')
        receiver = production.workorder_ids - sender
        sender.button_start(bypass=True)
        sender.button_finish()
        self.assertEqual(sender.state, 'done')

        buffer = io.BytesIO()
        Image.new('RGB', (40, 30), 'red').save(buffer, 'PNG')

        self.authenticate('tiny_history_worker', 'tiny_history_worker')
        page = self.url_open(f'/my/workorder-history/{sender.id}')
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="o_wo_images"', page.text)
        self.assertIn(f'/my/workorders/{sender.id}/images/send', page.text)
        csrf_token = re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            f'/my/workorders/{sender.id}/images/send',
            data={'csrf_token': csrf_token, 'target_workorder_id': receiver.id,
                  'note': 'Cắt xong', 'image_return': 'history'},
            files=[('images', ('a.png', buffer.getvalue(), 'image/png'))])
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'/my/workorder-history/{sender.id}', response.url)
        image = receiver.received_image_ids
        self.assertEqual(len(image), 1)
        self.assertEqual(image.workorder_id, sender)
        # Ảnh đã gửi hiện trên trang lịch sử và xem được
        self.assertIn(f'/my/workorders/{sender.id}/images/{image.id}?size=small', response.text)
        self.assertEqual(self.url_open(f'/my/workorders/{sender.id}/images/{image.id}').status_code, 200)

        # Lỗi (chưa chọn công đoạn nhận) quay về trang lịch sử kèm thông báo
        response = self.url_open(
            f'/my/workorders/{sender.id}/images/send',
            data={'csrf_token': csrf_token, 'image_return': 'history'},
            files=[('images', ('b.png', buffer.getvalue(), 'image/png'))])
        self.assertIn(f'/my/workorder-history/{sender.id}', response.url)
        self.assertIn('alert-danger', response.text)
        self.assertEqual(len(receiver.received_image_ids), 1)

        # Xoá ảnh từ trang lịch sử
        self.url_open(f'/my/workorders/{sender.id}/images/{image.id}/delete',
                      data={'csrf_token': csrf_token, 'image_return': 'history'})
        self.assertFalse(image.exists())

        # Người ngoài không gửi được
        self.authenticate('tiny_history_outsider', 'tiny_history_outsider')
        home = self.url_open('/my/home').text
        outsider_csrf = re.search(r'csrf_token: "([^"]+)"|name="csrf_token"[^>]*?value="([^"]+)"', home)
        outsider_csrf = outsider_csrf.group(1) or outsider_csrf.group(2)
        response = self.url_open(f'/my/workorders/{sender.id}/images/send',
                                 data={'csrf_token': outsider_csrf, 'target_workorder_id': receiver.id},
                                 files=[('images', ('c.png', buffer.getvalue(), 'image/png'))])
        self.assertEqual(response.status_code, 404)
        self.assertFalse(receiver.received_image_ids)
