{
    'name': 'Enrollment System',
    'version': '19.0.1.6.63',
    'category': 'Education',
    'summary': 'Student enrollment and academic management',
    'description': """
        Enrollment System
        =================
        Manages student enrollment and academic information.
    """,
    'author': 'Rith',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'school_system',
        'purchase_stock',
        'account',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/record_rules.xml',

        'data/student_sequence.xml',
        'data/enrollment_sequence.xml',
        'data/major_sequence.xml',
        'data/study_hold_sequence.xml',
        'data/term_generator.xml',
        'data/schedule_generator.xml',

        'views/term_views.xml',
        'views/major_views.xml',
        'views/supply_views.xml',
        'views/student_views.xml',
        'views/subject_views.xml',
        'views/schedule_views.xml',
        'views/class_schedule_views.xml',
        'views/teacher_views.xml',
        'views/school_filter_views.xml',
        'views/score_major_views.xml',
        'views/class_attendance_major_views.xml',
        'views/enrollment_views.xml',
        'views/school_student_views.xml',
        'views/school_student_my_profile_views.xml',
        'views/student_certificate_views.xml',
        'views/school_student_academic_stage_views.xml',
        'views/study_hold_views.xml',
        'report/enrollment_receipt_templates.xml',
        'report/student_year_certificate_templates.xml',
        'views/menus.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'enroll_system/static/src/css/student.css',
            'enroll_system/static/src/scss/academic_system.scss',
            'enroll_system/static/src/scss/classroom_workspace.scss',
            'enroll_system/static/src/css/classroom_schedule_cards.css',
            'enroll_system/static/src/css/enrollment_fees.css',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
}