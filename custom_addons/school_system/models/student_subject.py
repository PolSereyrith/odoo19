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

    credit = fields.Float(
        string='Credits',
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

    active = fields.Boolean(
        string='Active',
        default=True,
    )