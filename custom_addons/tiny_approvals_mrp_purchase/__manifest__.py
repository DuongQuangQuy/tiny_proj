# -*- coding: utf-8 -*-

{
    'name': "Tiny: Approvals Mrp Purchase",
    'summary': "Tiny: Approvals Mrp Purchase",
    'description': "Tiny: Approvals Mrp Purchase. Duyệt mua hàng thì tự tạo PO nháp, duyệt bổ sung hàng thì tự cộng tồn kho.",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Approvals/Mrp',
    'version': '19.0.0.1',
    'license': 'LGPL-3',
    'depends': [
        'tiny_approvals_mrp', 'approvals_purchase_stock'
    ],
    'data': [
        'views/approval_request_views.xml',
    ],
    'installable': True,
}
