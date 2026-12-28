# -*- coding: utf-8 -*-

{
    'name': "Tiny: HR Holidays",
    'summary': "Tiny: HR Holidays",
    'description': "Tiny: HR Holidays. Nhân viên xin nghỉ phép, xem số phép còn lại và hủy đơn trên portal.",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Human Resources/Time Off',
    'version': '19.0.0.1',
    'license': 'LGPL-3',
    'depends': [
        'hr_holidays', 'portal', 'website'
    ],
    'data': [
        'views/hr_leave_portal_template.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'tiny_hr_holidays/static/src/interactions/**/*',
        ],
        'web.assets_tests': [
            'tiny_hr_holidays/static/tests/tours/**/*',
        ],
    },
    'installable': True,
}
