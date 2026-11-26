{
    'name': 'School Academy Suite',
    'version': '19.0.1.0.10',
    'category': 'Education',
    'summary': 'School portals, learning work, calendar integration and native Odoo bridges',
    'description': """
School Academy Suite
====================
Extends the existing School System, Enrollment System and Calendar modules.
Adds teacher profiles, role-based academic workspaces, assignments, exams,
holiday-aware attendance generation, and links to Contacts, Employees,
Sales, Invoicing, eLearning, Surveys and the Odoo calendar.
""",
    'author': 'School System',
    'license': 'LGPL-3',
    'depends': [
        'school_system',
        'enroll_system',
        'custom_calendar',
        'contacts',
        'hr',
        'calendar',
        'crm',
        'sale_management',
        'account',
        'survey',
        'website_slides',
        'mail',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/record_rules.xml',
        'views/teacher_profile_views.xml',
        'views/learning_views.xml',
        'views/schedule_calendar_views.xml',
        'views/calendar_views.xml',
        'views/integration_views.xml',
        'views/learning_actions.xml',
        'views/menus.xml',
        'views/menu_visibility.xml',
        'data/schedule_calendar_cron.xml',
        'data/refresh_schedule_calendar.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'school_academy_suite/static/src/scss/school_academy.scss',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
