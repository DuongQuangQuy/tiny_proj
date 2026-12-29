# -*- coding: utf-8 -*-

{
    'name': "Tiny: HR Overtime",
    'summary': "Tiny: HR Overtime",
    'description': "Tiny: HR Overtime. Nhân viên đăng ký tăng ca trên portal, quản lý duyệt ở backend. "
                   "Giờ tăng ca tính lương lấy theo giờ được duyệt trên phiếu, không tách từ chấm công.",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Human Resources/Attendances',
    'version': '19.0.0.1',
    'license': 'LGPL-3',
    'depends': [
        'hr_attendance', 'portal', 'website'
    ],
    'data': [
        'security/tiny_overtime_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/tiny_overtime_type_data.xml',
        'wizard/tiny_overtime_refuse_wizard_views.xml',
        'views/tiny_overtime_type_views.xml',
        'views/tiny_overtime_request_views.xml',
        'views/res_config_settings_views.xml',
        'views/tiny_overtime_portal_templates.xml',
        'views/menus.xml',
    ],
    'installable': True,
}
