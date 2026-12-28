# -*- coding: utf-8 -*-

{
    'name': "Tiny: Account Inter Company",
    'summary': "Đồng bộ hóa đơn và thanh toán giữa công ty sản xuất và công ty thương mại",
    'description': """
Công ty sản xuất hoặc công ty thương mại xác nhận hóa đơn cho bên kia thì hóa đơn đối ứng tự được tạo và xác nhận.
Thanh toán giữa 2 công ty cũng tự tạo thanh toán đối ứng và khớp vào hóa đơn đối ứng.
    """,
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Accounting',
    'version': '19.0.0.4',
    'license': 'LGPL-3',
    'depends': [
        'account', 'tiny_sale_purchase_stock',
    ],
    'data': [
        'views/res_company_views.xml',
        'views/account_journal_views.xml',
        'views/account_move_views.xml',
        'views/account_payment_views.xml',
        'views/purchase_views.xml',
    ],
    'installable': True,
}
