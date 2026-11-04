from odoo import api, fields, models

class SchoolTeacher(models.Model):
    _name = 'school.teacher'
    _inherit = ['image.mixin']
    _description = 'School Teacher'
    _rec_name = 'name'
    _order = 'id asc'

    name = fields.Char(
        string='Teacher Name',
        required=True,
    )

    employee_id = fields.Char(
        string='Employee ID',
        required=True,
        copy=False,
        readonly=True,
        default='New',
    )

    phone = fields.Char(
        string='Phone',
    )

    email = fields.Char(
        string='Email',
    )

    subject = fields.Char(
        string='Specialization',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    notes = fields.Text(
        string='Notes',
    )

    student_ids = fields.One2many(
        'school.student',
        'teacher_id',
        string='Students',
    )

    student_count = fields.Integer(
        string='Assigned Students',
        compute='_compute_student_count',
    )

    @api.depends('student_ids')
    def _compute_student_count(self):
        for teacher in self:
            teacher.student_count = len(teacher.student_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('employee_id', 'New') == 'New':
                vals['employee_id'] = self.env['ir.sequence'].next_by_code(
                    'school.teacher'
                ) or 'New'

        return super().create(vals_list)