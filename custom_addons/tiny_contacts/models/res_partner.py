from datetime import date

from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"
    _rec_names_search = ['complete_name', 'code', 'code_old', 'email', 'ref', 'vat', 'company_registry']

    code = fields.Char(
        string='Code',
        copy=False,
        index=True,
    )
    code_old = fields.Char(
        string='Old Code',
    )
    birthday = fields.Date(
        string='Date of Birth'
    )
    partner_referral_id = fields.Many2one(
        'res.partner',
        string='Referrer'
    )

    note_size = fields.Text(string='Measurement Notes')
    note_supplier = fields.Text(string='Vendor Notes')

    partner_type = fields.Selection(
        selection=[
            ('supplier', 'Vendor'),
            ('pre_customer', 'Prospect'),
            ('customer', 'Customer'),
        ],
        string='Partner Type',
        default='pre_customer',
    )
    social = fields.Char(string='Social')
    personal_contact = fields.Char(string='Contact Person')

    def _ensure_partner_sequence_range(self):
        """Tạo date range cho năm hiện tại nếu chưa tồn tại"""

        seq = self.env.ref("tiny_contacts.seq_code_partner")

        today = fields.Date.today()
        year = today.year

        date_range = self.env["ir.sequence.date_range"].search([
            ("sequence_id", "=", seq.id),
            ("date_from", "<=", today),
            ("date_to", ">=", today),
        ], limit=1)

        if not date_range:
            self.env["ir.sequence.date_range"].create({
                "sequence_id": seq.id,
                "date_from": date(year, 1, 1),
                "date_to": date(year, 12, 31),
                "number_next": 1,
            })

        return seq

    def _get_max_partner_code_number(self):
        """Số lớn nhất trong mã KH dạng X-YY-NNNN (kể cả mã import, KH lưu trữ, mọi công ty)."""
        # mã vừa gán có thể còn trong cache, phải ghi xuống DB trước khi đọc bằng SQL
        self.env['res.partner'].flush_model(['code'])
        self.env.cr.execute(r"""
            SELECT MAX(substring(code FROM '-([0-9]+)$')::bigint)
            FROM res_partner
            WHERE code ~ '^[^-]+-[0-9]{2}-[0-9]{1,7}$'
        """)
        return self.env.cr.fetchone()[0] or 0

    def _sync_partner_sequence_with_codes(self):
        """Phần số của mã KH chạy liên tục qua các năm, nhưng mã cũ được import nên bộ đếm sequence
        không biết. Nếu bộ đếm đang nhỏ hơn hoặc bằng số lớn nhất đã có thì đẩy lên số kế tiếp."""
        seq = self.env.ref("tiny_contacts.seq_code_partner").sudo()
        counter = seq
        if seq.use_date_range:
            today = fields.Date.today()
            counter = self.env["ir.sequence.date_range"].sudo().search([
                ("sequence_id", "=", seq.id),
                ("date_from", "<=", today),
                ("date_to", ">=", today),
            ], limit=1) or seq
        max_number = self._get_max_partner_code_number()
        # number_next_actual đọc từ sequence PostgreSQL, giá trị trong cache có thể đã cũ sau nextval
        counter.invalidate_recordset(['number_next_actual'])
        if counter.number_next_actual <= max_number:
            counter.write({"number_next": max_number + 1})

    def _generate_partner_code(self):
        self.ensure_one()

        self._ensure_partner_sequence_range()
        self._sync_partner_sequence_with_codes()

        sequence = self.env["ir.sequence"].next_by_code(
            "res.partner.code"
        ) or "0001"

        name = (self.name or "").strip()

        if name:
            words = name.split()
            # KH Việt Nam (hoặc chưa chọn quốc gia): chữ đầu của từ cuối (tên).
            # KH nước ngoài: chữ đầu của từ đầu tiên.
            country_code = self.country_id.code
            if country_code and country_code != "VN":
                first_char = words[0][0].upper()
            else:
                first_char = words[-1][0].upper()
        else:
            first_char = "X"

        year = fields.Date.today().strftime("%y")

        return f"{first_char}-{year}-{sequence}"

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)

        for partner in partners:
            if not partner.code and partner.partner_type == 'customer':
                partner.code = partner._generate_partner_code()

        return partners

    def action_set_customer(self):
        for partner in self:
            if partner.partner_type != 'pre_customer':
                continue

            partner.partner_type = 'customer'

            if not partner.code:
                partner.code = partner._generate_partner_code()