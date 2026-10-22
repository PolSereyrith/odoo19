from odoo import fields, models

class SchoolStudentSubject(models.Model):
    _name = 'school.student.subject'
    _description = 'Student Subject'
    _rec_name = 'subject_name'
    _order = 'subject_code, subject_name'

    student_id = fields.Many2one(
        'school.student',
        string='Student',
        required=True,
        ondelete='cascade',
    )

    subject_code = fields.Char(
        string='Subject Code',
        required=True,
        readonly=True,
    )

    subject_name = fields.Char(
        string='Subject Name',
        required=True,
        readonly=True,
    )

    term_name = fields.Char(
        string='Academic Term',
        readonly=True,
    )

    schedule_display = fields.Text(
        string='Schedules',
        readonly=True,
    )

    # Stored as an integer reference to avoid a dependency cycle: school_system
    # is installed before enroll_system.
    enrollment_id = fields.Integer(string='Enrollment Record ID', readonly=True, index=True)
    enroll_subject_id = fields.Integer(string='Enrollment Subject ID', readonly=True, index=True)
    class_id = fields.Many2one('school.classroom', string='Class', readonly=True, ondelete='set null')
    shift = fields.Selection([('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night')], string='Shift', readonly=True)
    is_makeup = fields.Boolean(string='Makeup Subject', default=False, readonly=True, index=True)

    active = fields.Boolean(
        string='Active',
        default=True,
    )