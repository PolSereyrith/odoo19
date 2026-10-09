from odoo import fields, models


class SchoolClassroom(models.Model):
    _name = 'school.classroom'
    _description = 'School Classroom'
    _rec_name = 'name'
    _order = 'name'

    name = fields.Char(
        string='Class Name',
        required=True,
    )

    code = fields.Char(
        string='Class Code',
        required=True,
        copy=False,
    )

    teacher_id = fields.Many2one(
        'school.teacher',
        string='Teacher',
        ondelete='set null',
    )

    student_ids = fields.One2many(
        'school.student',
        'class_id',
        string='Students',
    )

    capacity = fields.Integer(
        string='Capacity',
        default=30,
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    description = fields.Text(
        string='Description',
    )