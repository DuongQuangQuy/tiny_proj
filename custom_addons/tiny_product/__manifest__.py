# -*- coding: utf-8 -*-

{
    'name': "Tiny: Product",
    'summary': "Tiny: Product",
    'description': "Tiny: Product",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Product',
    'version': '19.0.0.4',
    'license': 'LGPL-3',
    'depends': [
        'base', 'product'
    ],
    'data': [
        # 'data/sequence.xml',
        # 'views/sale_views.xml',
        'security/ir.model.access.csv',
        'data/ir_actions_server.xml',
        'views/product_views.xml',
        'wizard/product_item_label_views.xml',
        'report/product_item_label_report.xml',
        # 'views/account_move_views.xml',
        # 'report/ir_actions_report.xml',
        # 'report/ir_actions_report_templates.xml',

    ],
    'application': True,
    'installable': True,
}
