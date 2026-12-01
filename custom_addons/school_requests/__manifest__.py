{
    'name': 'School Requests',
    'version': '19.0.1.0.6',
    'category': 'Education',
    'summary': 'Student leave permissions and school supply purchasing requests',
    'description': """
School Requests
===============
Adds student leave permission requests with teacher approval, and student
supplies requests with administrator approval and integration to Odoo Purchase.
Uses the existing School System Student, Teacher and Administrator roles.
""",
    'author': 'School System',
    'license': 'LGPL-3',
    'depends': [
        'school_academy_suite',
        'purchase_stock',
        'mail',
    ],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'security/record_rules.xml',
        'data/sequences.xml',
        'data/supply_request_mail_template.xml',
        'report/supply_request_report.xml',
        'views/leave_request_views.xml',
        'views/supply_request_views.xml',
        'views/procurement_report_views.xml',
        'views/procurement_partner_purchase_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
