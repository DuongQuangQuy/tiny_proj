from odoo import models


class AccountTax(models.Model):
    _inherit = 'account.tax'

    def _get_intercompany_taxes(self, company, type_tax_use, preferred_taxes):
        """Thuế của công ty đối ứng cùng thuế suất với thuế trên hóa đơn gốc. Thuế trên SO/PO của 2 công ty có thể khác
        nhau nên phải theo hóa đơn gốc, nếu không hai hóa đơn lệch tổng tiền.

        :param preferred_taxes: thuế trên dòng đơn hàng hoặc sản phẩm, được ưu tiên nếu đúng thuế suất
        """
        taxes = self.browse()
        for tax in self:
            candidates = self.search([
                ('company_id', '=', company.id), ('type_tax_use', '=', type_tax_use),
                ('amount_type', '=', tax.amount_type), ('amount', '=', tax.amount),
            ])
            taxes |= candidates.sorted(lambda candidate: (
                candidate.price_include != tax.price_include,
                candidate not in preferred_taxes,
                candidate.name != tax.name,
                candidate.sequence, candidate.id,
            ))[:1]
        return taxes
