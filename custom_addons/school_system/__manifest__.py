{
    'name': 'School System',
    'version': '19.0.1.0.0',
    'category': 'Education',
    'summary': 'School student and classroom management',
    'description': """
        School System
        =============
        Manages students, teachers, and classrooms
        received from the Enrollment System.
    """,
    'author': 'Rith',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'web',
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/student_views.xml',
        'views/teacher_views.xml',
        'views/classroom_views.xml',
        'views/menus.xml',
        'views/score_views.xml',
        'data/teacher_sequence.xml',
        'report/student_transcript_templates.xml',
        'views/school_dashboard.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'school_system/static/src/dashboard/school_dashboard.js',
            'school_system/static/src/dashboard/school_dashboard.xml',
            'school_system/static/src/dashboard/school_dashboard.scss',
        ],
    },
    'installable': True,
    'application': True,
}