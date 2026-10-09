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
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/student_views.xml',
        'views/teacher_views.xml',
        'views/classroom_views.xml',
        'views/menus.xml',
        'views/score_views.xml',
        'data/teacher_sequence.xml',
    ],
    'installable': True,
    'application': True,
}