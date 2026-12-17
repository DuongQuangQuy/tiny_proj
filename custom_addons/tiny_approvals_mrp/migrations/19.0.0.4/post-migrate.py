import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# Tên phiếu bổ sung hàng do portal tạo trước khi tách loại phê duyệt
REPLENISHMENT_PREFIXES = ('Phê duyệt bổ sung hàng - ', 'Replenishment Approval - ')


def migrate(cr, version):
    """Tách loại "Phê duyệt bổ sung hàng" (mrp_replenishment) khỏi mrp_stock:
    - mỗi công ty có danh mục mrp_stock mà chưa có danh mục bổ sung hàng thì tạo một bản, chép người duyệt;
    - chuyển phiếu bổ sung hàng cũ (không gắn lệnh sản xuất, đúng tiền tố tên) sang danh mục đó.
    Lỗi thì chỉ ghi log, không chặn nâng cấp."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    try:
        with cr.savepoint():
            _rename_purchase_type(env)
            _split_replenishment(env)
    except Exception:
        _logger.exception('tiny_approvals_mrp: could not split replenishment approval category')


def _rename_purchase_type(env):
    """Nhãn mrp_stock: "Phê duyệt kho MRP" -> "Phê duyệt mua hàng MRP". Nạp module không ghi đè bản dịch đã có."""
    env.cr.execute("""
        UPDATE ir_model_fields_selection s
           SET name = jsonb_set(s.name, '{vi_VN}', to_jsonb(%s::text))
          FROM ir_model_fields f
         WHERE s.field_id = f.id
           AND f.model = 'approval.category'
           AND f.name = 'approval_type'
           AND s.value = 'mrp_stock'
           AND s.name->>'vi_VN' = %s
    """, ('Phê duyệt mua hàng MRP', 'Phê duyệt kho MRP'))


def _split_replenishment(env):
    Category = env['approval.category']
    for company in Category.search([('approval_type', '=', 'mrp_stock')]).company_id:
        domain = [('company_id', '=', company.id)]
        source = Category.search(domain + [('approval_type', '=', 'mrp_stock')], limit=1)
        target = Category.search(domain + [('approval_type', '=', 'mrp_replenishment')], limit=1)
        if not target:
            target = source.with_company(company).copy({
                'name': 'Phê duyệt bổ sung hàng',
                'approval_type': 'mrp_replenishment',
                'company_id': company.id,
                'approver_ids': [(0, 0, {
                    'user_id': approver.user_id.id,
                    'required': approver.required,
                    'sequence': approver.sequence,
                }) for approver in source.approver_ids],
            })
        # SQL: đổi category_id qua ORM sẽ tính lại danh sách người duyệt, làm mất trạng thái đã duyệt
        env.cr.execute("""
            UPDATE approval_request r
               SET category_id = %s
              FROM approval_category c
             WHERE r.category_id = c.id
               AND c.approval_type = 'mrp_stock'
               AND c.company_id = %s
               AND r.mrp_production_id IS NULL
               AND (left(r.name, length(%s)) = %s OR left(r.name, length(%s)) = %s)
        """, (target.id, company.id, *[p for prefix in REPLENISHMENT_PREFIXES for p in (prefix, prefix)]))
        _logger.info('tiny_approvals_mrp: moved %s replenishment requests to category %s', env.cr.rowcount, target.id)
    env.invalidate_all()
