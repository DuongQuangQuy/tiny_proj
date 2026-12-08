from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPartnerCode(TransactionCase):

    def _number(self, code):
        return int(code.rsplit('-', 1)[1])

    def test_code_follows_max_imported_code(self):
        """Mã import có số lớn hơn bộ đếm thì mã mới nối tiếp số lớn nhất."""
        Partner = self.env['res.partner']
        max_number = Partner._get_max_partner_code_number()
        imported = max_number + 500
        # mã import của năm cũ, KH đã lưu trữ vẫn tính
        Partner.create({'name': 'Import Cũ', 'code': 'C-18-%04d' % imported, 'active': False})
        partner = Partner.create({'name': 'Nguyen Van Hai', 'partner_type': 'customer'})
        year = fields.Date.today().strftime('%y')
        self.assertEqual(partner.code, 'H-%s-%04d' % (year, imported + 1))
        # mã tiếp theo chạy tiếp bình thường
        partner2 = Partner.create({'name': 'Tran Thi Lan', 'partner_type': 'customer'})
        self.assertEqual(self._number(partner2.code), imported + 2)

    def test_counter_ahead_kept(self):
        """Bộ đếm đã lớn hơn mã có sẵn thì giữ nguyên, không lùi lại."""
        Partner = self.env['res.partner']
        first = Partner.create({'name': 'Le Van An', 'partner_type': 'customer'})
        # mã lạ không đúng dạng thì bỏ qua
        Partner.create({'name': 'Lạ', 'code': 'KH999999'})
        second = Partner.create({'name': 'Pham Binh', 'partner_type': 'customer'})
        self.assertEqual(self._number(second.code), self._number(first.code) + 1)
