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

    attendance_ids = fields.One2many(
        'school.attendance',
        'class_id',
        string='Attendance Records',
    )

    # Separate relational fields ensure each notebook page has its own shift filter.
    attendance_morning_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Morning Attendance',
        domain=[('shift', '=', 'morning')],
    )
    attendance_afternoon_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Afternoon Attendance',
        domain=[('shift', '=', 'afternoon')],
    )
    attendance_night_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Night Attendance',
        domain=[('shift', '=', 'night')],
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
    def action_prepare_shift_attendance(self):
        """Create today's attendance rows for students assigned to the selected shift."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        if shift not in ('morning', 'afternoon', 'night'):
            return False

        today = fields.Date.context_today(self)
        subject_records = self.env['school.student.subject'].search([
            ('class_id', '=', self.id),
            ('shift', '=', shift),
            ('active', '=', True),
        ])
        students = subject_records.mapped('student_id').filtered(
            lambda student: student.active and student.status == 'active'
        )
        Attendance = self.env['school.attendance']
        for student in students:
            existing = Attendance.search([
                ('student_id', '=', student.id),
                ('date', '=', today),
            ], limit=1)
            if not existing:
                Attendance.create({
                    'class_id': self.id,
                    'shift': shift,
                    'student_id': student.id,
                    'date': today,
                    'status': 'present',
                })
            elif existing.class_id == self and existing.shift == shift:
                continue
        return {'type': 'ir.actions.client', 'tag': 'reload'}
