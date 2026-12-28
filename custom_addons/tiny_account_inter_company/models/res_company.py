from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sync_intercompany_invoice = fields.Boolean(
        string='Synchronize Inter-Company Invoices',
        help='When this company or the manufacturing company confirms an invoice for the other one, '
             'the counterpart invoice is created and confirmed in the other company.')
    sync_intercompany_invoice_state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted')],
        string='Inter-Company Invoice Status', default='posted',
        help='Status of the invoice created automatically in the other company.')
    sync_intercompany_payment = fields.Boolean(
        string='Synchronize Inter-Company Payments',
        help='When this company or the manufacturing company confirms a payment with the other one, '
             'the counterpart payment is created in the other company and matched with the counterpart invoices.')
    intercompany_payment_journal_id = fields.Many2one(
        'account.journal', string='Inter-Company Payment Journal', check_company=True,
        domain="[('type', 'in', ('bank', 'cash'))]",
        help='Journal of this company used for the payments created automatically from the other company. '
             'If empty, the first journal of the same type as the original payment is used.')

    def _get_intercompany_counterpart(self, partner, flag):
        """Công ty đối ứng của chứng từ, rỗng nếu đối tác không phải bên kia hoặc chưa bật đồng bộ.
        Cờ đồng bộ đặt trên công ty thương mại, áp dụng cho cả hai chiều.

        :param partner: đối tác trên hóa đơn/thanh toán của công ty `self`
        :param flag: tên trường cờ đồng bộ
        """
        self.ensure_one()
        company = self.sudo()
        empty = company.browse()
        partner = partner.sudo().commercial_partner_id
        if not partner or not (company.is_service or company.is_mrp):
            return empty
        counterpart = company.search([('partner_id', '=', partner.id), ('id', '!=', company.id)], limit=1)
        if company.is_service and counterpart.is_mrp:
            return counterpart if company[flag] else empty
        if company.is_mrp and counterpart.is_service:
            return counterpart if counterpart[flag] else empty
        return empty
