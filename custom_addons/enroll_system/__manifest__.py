{
    'name': 'Enrollment System',
    'version': '19.0.1.2.0',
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
    ],
    'data': [
        'security/ir.model.access.csv',

        'data/student_sequence.xml',
        'data/enrollment_sequence.xml',
        'data/study_hold_sequence.xml',
        'data/term_generator.xml',
        'data/schedule_generator.xml',

        'views/term_views.xml',
        'views/student_views.xml',
        'views/subject_views.xml',
        'views/schedule_views.xml',
        'views/class_schedule_views.xml',
        'views/enrollment_views.xml',
        'views/school_student_views.xml',
        'views/school_student_academic_stage_views.xml',
        'views/study_hold_views.xml',
        'views/menus.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'enroll_system/static/src/css/student.css',
        ],
    },
    'installable': True,
    'application': True,
}