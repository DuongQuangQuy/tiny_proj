# -*- coding: utf-8 -*-

{
    'name': "Tiny: HR Attendance",
    'summary': "Tiny: HR Attendance",
    'description': "Tiny: HR Attendance. Nhân viên điểm danh vào ca, ra ca trên portal, kiểm tra GPS theo vị trí cấu hình ở backend.",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Human Resources/Attendances',
    'version': '19.0.0.1',
    'license': 'LGPL-3',
    'depends': [
        'hr_attendance', 'portal', 'website'
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/tiny_attendance_location_security.xml',
        'views/tiny_attendance_location_views.xml',
        'views/hr_attendance_views.xml',
        'views/hr_attendance_portal_template.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'tiny_hr_attendance/static/src/interactions/**/*',
        ],
        'web.assets_backend': [
            'tiny_hr_attendance/static/src/widgets/**/*',
        ],
        'web.assets_tests': [
            'tiny_hr_attendance/static/tests/tours/**/*',
        ],
    },
    'installable': True,
}
