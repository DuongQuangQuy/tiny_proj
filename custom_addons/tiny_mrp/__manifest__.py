# -*- coding: utf-8 -*-

{
    'name': "Tiny: Mrp",
    'summary': "Tiny: Mrp",
    'description': "Tiny: Mrp",
    'author': "Tiny",
    'website': "https://tiny.com.vn/",
    'category': 'Mrp',
    'version': '19.0.0.5',
    'license': 'LGPL-3',
    'depends': [
        'base', 'mrp', 'portal', 'website', 'tiny_product'
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/mrp_workorder_priority_data.xml',
        'views/res_users_views.xml',
        'views/mrp_workcenter_views.xml',
        'views/mrp_routing_workcenter_views.xml',
        'views/mrp_workorder_views.xml',
        'views/mrp_reason_views.xml',
        'views/mrp_workorder_priority_views.xml',
        'views/mrp_workorder_portal_template.xml',
        'views/mrp_production_views.xml',
        'views/mrp_production_portal_template.xml',
        'views/mrp_material_supplement_views.xml',
        'views/mrp_material_supplement_portal_template.xml',
        'views/menus.xml',

    ],
    'assets': {
        'web.assets_frontend': [
            'tiny_mrp/static/src/css/portal_css.scss',
        ],
    },
    'application': True,
    'installable': True,
}
