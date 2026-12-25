import base64
import re

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestPortalProduction(HttpCase):

    def test_01_portal_production_stock_on_hand(self):
        """Trang portal lệnh sản xuất hiện cột tồn kho thực tế của từng thành phần."""
        admin = self.env.ref('base.user_admin')
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        product = self.env['product.product'].create({'name': 'Áo test portal', 'is_storable': True})
        enough = self.env['product.product'].create({'name': 'Vải đủ test', 'is_storable': True})
        missing = self.env['product.product'].create({'name': 'Vải thiếu test', 'is_storable': True})
        self.env['stock.quant']._update_available_quantity(enough, warehouse.lot_stock_id, 10)
        self.env['stock.quant']._update_available_quantity(missing, warehouse.lot_stock_id, 1)
        production = self.env['mrp.production'].create({
            'product_id': product.id,
            'product_qty': 1,
            'picking_type_id': warehouse.manu_type_id.id,
            'user_mrp_stock_ids': [(6, 0, admin.ids)],
            'move_raw_ids': [
                (0, 0, {'product_id': enough.id, 'product_uom_qty': 3}),
                (0, 0, {'product_id': missing.id, 'product_uom_qty': 2}),
            ],
        })
        production.action_confirm()
        production.action_assign()
        admin.is_mrp_stock = True

        self.authenticate('admin', 'admin')
        response = self.url_open(f'/my/productions/{production.id}')
        self.assertEqual(response.status_code, 200)
        html = response.text
        self.assertIn('Còn khả dụng', html)

        def row_text(name):
            row = html[html.index(name):]
            row = row[:row.index('</tr>')]
            return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', row))

        # Còn khả dụng = tồn thực tế - đã giữ hàng: tồn 10, lệnh giữ 3 còn 7, màu xanh
        self.assertIn('7.00', row_text('Vải đủ test'))
        self.assertIn('text-success', html[html.index('Vải đủ test'):html.index('Vải thiếu test')])
        # Tồn 1, lệnh giữ hết 1 thì còn 0, màu đỏ
        self.assertIn('0.00', row_text('Vải thiếu test'))
        missing_row = html[html.index('Vải thiếu test'):]
        self.assertIn('text-danger', missing_row[:missing_row.index('</tr>')])

        # Trang chi tiết dòng NVL: tồn thực tế 10, lệnh giữ 3, còn khả dụng 7
        move = production.move_raw_ids.filtered(lambda m: m.product_id == enough)
        self.assertEqual(move.quantity, 3)
        move_url = f'/my/productions/{production.id}/move/{move.id}'
        detail = self.url_open(move_url).text

        def page_text(page):
            return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', page))

        text = page_text(detail)
        self.assertIn('Tồn thực tế 10.00', text)
        self.assertIn('Đã giữ hàng 3.00', text)
        self.assertIn('Còn khả dụng 7.00', text)

        # Kho nhập thêm chi tiết vượt tồn khả dụng (8 > 7) thì báo tạo yêu cầu phê duyệt, không thêm dòng
        csrf = re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', detail).group(1)
        response = self.url_open(f'{move_url}/add-line', data={'csrf_token': csrf, 'quantity': '8'})
        self.assertIn('alert-danger', response.text)
        self.assertTrue('approval request' in response.text or 'phê duyệt' in response.text)
        self.assertEqual(move.quantity, 3)
        # Đúng bằng tồn khả dụng thì được
        self.url_open(f'{move_url}/add-line', data={'csrf_token': csrf, 'quantity': '7'})
        move.invalidate_recordset()
        self.assertEqual(move.quantity, 10)
        self.assertIn('Còn khả dụng 0.00', page_text(self.url_open(move_url).text))
        # Sửa dòng tăng lên khi đã hết tồn thì bị chặn, giảm xuống thì được
        line = move.move_line_ids.filtered(lambda ml: ml.quantity == 7)
        line_url = f'{move_url}/line/{line.id}/save'
        response = self.url_open(line_url, data={'csrf_token': csrf, 'quantity': '7.5'})
        self.assertIn('alert-danger', response.text)
        self.assertEqual(line.quantity, 7)
        self.url_open(line_url, data={'csrf_token': csrf, 'quantity': '5'})
        line.invalidate_recordset()
        self.assertEqual(line.quantity, 5)

    def _create_production_with_operations(self, operations):
        """MO đã xác nhận, kho đã xác nhận, các công đoạn giao cho admin. operations = [(tên, là công đoạn rập)]."""
        admin = self.env.ref('base.user_admin')
        product = self.env['product.product'].create({'name': 'Áo pass test', 'is_storable': True})
        component = self.env['product.product'].create({'name': 'Vải pass test', 'is_storable': True})
        operation_vals = []
        for index, (name, is_pattern) in enumerate(operations):
            workcenter = self.env['mrp.workcenter'].create({
                'name': f'Khu {name}', 'code': f'PASS_{product.id}_{index}', 'is_pattern': is_pattern,
                'user_mrp_ids': [(6, 0, admin.ids)]})
            operation_vals.append((0, 0, {'name': name, 'workcenter_id': workcenter.id, 'sequence': index}))
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1,
            'bom_line_ids': [(0, 0, {'product_id': component.id, 'product_qty': 1})],
            'operation_ids': operation_vals,
        })
        production = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1, 'bom_id': bom.id})
        production.action_confirm()
        return production

    def test_02_portal_pass_workorder(self):
        """Nút Pass trên portal hoàn thành công đoạn ngay, không ghi giờ làm và đánh dấu không tính KPI."""
        production = self._create_production_with_operations([('Thêu', False), ('May', False)])
        production.action_confirm_stock()
        workorder = production.workorder_ids.filtered(lambda wo: wo.name == 'Thêu')

        self.authenticate('admin', 'admin')
        page = self.url_open(f'/my/workorders/{workorder.id}')
        self.assertTrue('Pass (có sẵn)' in page.text or 'Pass (already made)' in page.text)

        # Admin có quyền sửa website nên Odoo chèn data-oe-* giữa name và value
        csrf_token = re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', page.text).group(1)
        response = self.url_open(f'/my/workorders/{workorder.id}/action',
                                 data={'action': 'pass', 'csrf_token': csrf_token})
        self.assertEqual(response.status_code, 200)
        workorder.invalidate_recordset()
        self.assertEqual(workorder.state, 'done')
        self.assertTrue(workorder.is_passed)
        self.assertFalse(workorder.time_ids, 'Pass không được ghi giờ làm')
        self.assertIn('Pass', self.url_open(f'/my/workorders/{workorder.id}').text)
        # Công đoạn còn lại vẫn làm bình thường, không bị đánh dấu pass
        self.assertFalse((production.workorder_ids - workorder).is_passed)

    def test_02b_portal_finish_confirm(self):
        """Nút Hoàn thành trên portal hỏi xác nhận trước khi gửi, xác nhận xong thì công đoạn hoàn thành."""
        production = self._create_production_with_operations([('Thêu', False), ('May', False)])
        production.action_confirm_stock()
        workorder = production.workorder_ids.filtered(lambda wo: wo.name == 'Thêu')
        url = f'/my/workorders/{workorder.id}'

        self.authenticate('admin', 'admin')
        csrf_token = re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', self.url_open(url).text).group(1)
        page = self.url_open(f'{url}/action', data={'action': 'start', 'csrf_token': csrf_token}).text
        workorder.invalidate_recordset()
        self.assertEqual(workorder.state, 'progress')
        forms = [form for form in re.findall(r'<form.*?</form>', page, re.S) if 'value="finish"' in form]
        self.assertEqual(len(forms), 1)
        self.assertIn('return confirm(', forms[0][:forms[0].index('>')])

        self.url_open(f'{url}/action', data={'action': 'finish', 'csrf_token': csrf_token})
        workorder.invalidate_recordset()
        self.assertEqual(workorder.state, 'done')

    def test_03_pass_respects_flow(self):
        """Không pass được khi quy trình chưa cho phép (kho chưa xác nhận)."""
        production = self._create_production_with_operations([('May', False)])
        workorder = production.workorder_ids
        with self.assertRaises(UserError):
            workorder.action_pass()
        self.assertFalse(workorder.is_passed)
        self.assertNotEqual(workorder.state, 'done')

    def test_04_pass_pattern_workorder(self):
        """Công đoạn rập có sẵn được pass, sau đó lệnh coi như rập đã xong."""
        production = self._create_production_with_operations([('Rập', True), ('May', False)])
        pattern = production.workorder_ids.filtered('is_pattern')
        pattern.action_pass()
        self.assertTrue(pattern.is_passed)
        self.assertTrue(production.pattern_workorders_done)

    def test_04b_last_done_workorder_on_list_and_portal(self):
        """Chỉ hiện công đoạn xong sau cùng (theo thứ tự công đoạn) trên list lệnh sản xuất và portal."""
        production = self._create_production_with_operations([('Cắt', False), ('Thêu', False), ('May', False)])
        production.user_mrp_stock_ids = self.env.ref('base.user_admin')
        self.assertFalse(production.last_done_workorder_name)

        production.action_confirm_stock()
        production.workorder_ids.filtered(lambda wo: wo.name == 'Cắt').action_pass()
        self.assertEqual(production.last_done_workorder_name, 'Cắt')
        # Xong Thêu thì chỉ còn hiện Thêu, không hiện lại Cắt
        production.workorder_ids.filtered(lambda wo: wo.name == 'Thêu').action_pass()
        self.assertEqual(production.last_done_workorder_name, 'Thêu')

        self.authenticate('admin', 'admin')
        for url in ('/my/productions', f'/my/productions/{production.id}'):
            text = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', self.url_open(url).text))
            self.assertIn('Đã xong Thêu', text)
            self.assertNotIn('Đã xong Cắt', text)

    def test_04c_pattern_done_badge_color(self):
        """Xong công đoạn rập thì badge "Đã xong" màu vàng, xong công đoạn khác thì màu xanh."""
        production = self._create_production_with_operations([('Rập', True), ('Cắt', False)])
        production.user_mrp_stock_ids = self.env.ref('base.user_admin')
        production.workorder_ids.filtered('is_pattern').action_pass()
        self.assertEqual(production._get_last_done_badge_class(), 'bg-warning text-dark')

        self.authenticate('admin', 'admin')
        badge = '<span class="badge bg-warning text-dark">Đã xong Rập</span>'
        for url in ('/my/productions', f'/my/productions/{production.id}'):
            self.assertIn(badge, re.sub(r'\s+', ' ', self.url_open(url).text))

        production.state_pattern = 'confirmed'
        production.action_confirm_stock()
        production.workorder_ids.filtered(lambda wo: wo.name == 'Cắt').action_pass()
        self.assertEqual(production.last_done_workorder_name, 'Cắt')
        self.assertEqual(production._get_last_done_badge_class(), 'bg-success')

    def test_04d_workorders_workable_first(self):
        """Portal lệnh công việc: công đoạn sẵn sàng, không bị khóa lên trước công đoạn chưa làm được."""
        older = self._create_production_with_operations([('Cắt', False), ('May', False)])
        newer = self._create_production_with_operations([('Thêu', False)])
        older.date_start = '2026-01-01 08:00:00'
        newer.date_start = '2026-01-02 08:00:00'
        (older | newer).action_confirm_stock()
        cut, sew = older.workorder_ids.sorted('sequence')
        embroider = newer.workorder_ids
        self.assertEqual(cut.state, 'ready')
        self.assertEqual(embroider.state, 'ready')
        self.assertNotEqual(sew.state, 'ready')

        self.authenticate('admin', 'admin')
        html = self.url_open('/my/workorders').text
        links = [html.index(f'/my/workorders/{wo.id}&#39;') for wo in (cut, embroider, sew)]
        self.assertEqual(links, sorted(links))
        # Mỗi dòng hiện sản phẩm của lệnh sản xuất
        row = html[links[0]:html.index('</tr>', links[0])]
        self.assertIn(f'<td>{older.product_id.display_name}</td>', re.sub(r'<td[^>]*>', '<td>', row))

    def _png_bytes(self, color='red'):
        import io
        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (40, 30), color).save(buffer, 'PNG')
        return buffer.getvalue()

    def test_05_portal_send_image_between_workorders(self):
        """Công đoạn A gửi ảnh sang công đoạn B; B thấy ảnh, công đoạn lệnh khác không xem được."""
        production = self._create_production_with_operations([('Thêu', False), ('May', False)])
        production.action_confirm_stock()  # để công đoạn May hiện trong danh sách lệnh
        sender = production.workorder_ids.filtered(lambda wo: wo.name == 'Thêu')
        receiver = production.workorder_ids - sender
        other = self._create_production_with_operations([('Thêu', False)]).workorder_ids

        self.authenticate('admin', 'admin')
        page = self.url_open(f'/my/workorders/{sender.id}')
        self.assertIn(f'/my/workorders/{sender.id}/images/send', page.text)
        csrf_token = re.search(r'name="csrf_token"[^>]*?value="([^"]+)"', page.text).group(1)
        response = self.url_open(
            f'/my/workorders/{sender.id}/images/send',
            data={'csrf_token': csrf_token, 'target_workorder_id': receiver.id, 'note': 'Thêu xong'},
            files=[('images', ('a.png', self._png_bytes('red'), 'image/png')),
                   ('images', ('b.png', self._png_bytes('blue'), 'image/png'))])
        self.assertEqual(response.status_code, 200)
        images = receiver.received_image_ids
        self.assertEqual(len(images), 2)
        self.assertEqual(images.workorder_id, sender)
        self.assertEqual(set(images.mapped('note')), {'Thêu xong'})
        self.assertEqual(images.user_id, self.env.ref('base.user_admin'))

        # Công đoạn nhận hiển thị ảnh, danh sách lệnh có huy hiệu số ảnh
        image = images[0]
        receiver_page = self.url_open(f'/my/workorders/{receiver.id}').text
        self.assertIn(f'/my/workorders/{receiver.id}/images/{image.id}?size=small', receiver_page)
        self.assertIn('Thêu xong', receiver_page)
        self.assertIn('fa-camera', self.url_open('/my/workorders').text)
        # Xem ảnh được từ công đoạn nhận và gửi; không xem được qua công đoạn lệnh khác
        full = self.url_open(f'/my/workorders/{receiver.id}/images/{image.id}')
        self.assertEqual(full.status_code, 200)
        self.assertTrue(full.headers['Content-Type'].startswith('image/'))
        self.assertEqual(self.url_open(f'/my/workorders/{sender.id}/images/{image.id}?size=small').status_code, 200)
        self.assertEqual(self.url_open(f'/my/workorders/{other.id}/images/{image.id}').status_code, 404)

        # Không gửi được sang công đoạn của lệnh khác
        response = self.url_open(
            f'/my/workorders/{sender.id}/images/send',
            data={'csrf_token': csrf_token, 'target_workorder_id': other.id},
            files=[('images', ('c.png', self._png_bytes(), 'image/png'))])
        self.assertIn('alert-danger', response.text)
        self.assertFalse(other.received_image_ids)
        # File không phải ảnh bị từ chối
        response = self.url_open(
            f'/my/workorders/{sender.id}/images/send',
            data={'csrf_token': csrf_token, 'target_workorder_id': receiver.id},
            files=[('images', ('x.txt', b'hello', 'text/plain'))])
        self.assertIn('alert-danger', response.text)
        self.assertEqual(len(receiver.received_image_ids), 2)

        # Người gửi xoá ảnh đã gửi; công đoạn nhận không xoá được
        self.assertEqual(self.url_open(f'/my/workorders/{receiver.id}/images/{image.id}/delete',
                                       data={'csrf_token': csrf_token}).status_code, 404)
        self.url_open(f'/my/workorders/{sender.id}/images/{image.id}/delete', data={'csrf_token': csrf_token})
        self.assertFalse(image.exists())
        self.assertEqual(len(receiver.received_image_ids), 1)

    def test_06_workorder_image_constraints(self):
        """Không gửi ảnh cho chính mình hoặc cho công đoạn lệnh khác."""
        production = self._create_production_with_operations([('Rập', True), ('May', False)])
        other = self._create_production_with_operations([('Thêu', False)]).workorder_ids
        workorder = production.workorder_ids[0]
        image = base64.b64encode(self._png_bytes())
        Image = self.env['mrp.workorder.image']
        with self.assertRaises(ValidationError):
            Image.create({'workorder_id': workorder.id, 'target_workorder_id': workorder.id, 'image': image})
        with self.assertRaises(ValidationError):
            Image.create({'workorder_id': workorder.id, 'target_workorder_id': other.id, 'image': image})
        self.assertEqual(workorder._get_image_target_workorders(), production.workorder_ids - workorder)

    def test_07_portal_production_priority(self):
        """Mức ưu tiên lệnh sản xuất hiện trên portal kho; lệnh ưu tiên cao nhất lên đầu, badge đỏ."""
        admin = self.env.ref('base.user_admin')
        admin.is_mrp_stock = True
        Priority = self.env['mrp.workorder.priority']
        top = Priority.search([], limit=1)
        normal = Priority.search([('id', '!=', top.id)], limit=1) or Priority.create({'name': 'Thường test', 'sequence': 99})
        product = self.env['product.product'].create({'name': 'Áo ưu tiên test', 'is_storable': True})
        component = self.env['product.product'].create({'name': 'Vải ưu tiên test', 'is_storable': True})

        def create_mo(priority, state='confirmed'):
            mo = self.env['mrp.production'].create({
                'product_id': product.id,
                'product_qty': 2,
                'user_mrp_stock_ids': [(6, 0, admin.ids)],
                'priority_id': priority.id,
                'move_raw_ids': [(0, 0, {'product_id': component.id, 'product_uom_qty': 1})],
            })
            if state != 'draft':
                mo.action_confirm()
            if state == 'progress':
                mo.qty_producing = 1
            self.assertEqual(mo.state, state)
            return mo

        # Tạo trước để id nhỏ nhất: nếu chỉ xếp theo lệnh mới thì sẽ nằm dưới
        mo_none_progress_old = create_mo(Priority, 'progress')
        mo_none_progress = create_mo(Priority, 'progress')
        mo_normal_progress = create_mo(normal, 'progress')
        mo_top = create_mo(top)
        mo_normal = create_mo(normal)
        mo_none = create_mo(Priority)  # chưa gán: tạo sau nhưng xếp dưới lệnh có ưu tiên
        mo_none_new = create_mo(Priority)
        mo_none_draft = create_mo(Priority, 'draft')
        self.assertTrue(mo_top._is_top_priority())
        self.assertFalse(mo_normal._is_top_priority())
        self.assertFalse(mo_none._is_top_priority())

        self.authenticate('admin', 'admin')
        html = self.url_open('/my/productions').text
        self.assertTrue('Mức ưu tiên' in html or 'Priority Level' in html)
        pos = [html.index(mo.full_name or mo.name) for mo in (
            mo_top, mo_normal_progress, mo_normal,
            mo_none_progress, mo_none_progress_old, mo_none_new, mo_none, mo_none_draft)]
        self.assertEqual(pos, sorted(pos), 'Xếp theo mức ưu tiên, rồi trạng thái, rồi lệnh mới trước')

        detail = self.url_open(f'/my/productions/{mo_top.id}').text
        self.assertIn(top.name, detail)
        self.assertIn('badge fs-6 bg-danger', detail)
