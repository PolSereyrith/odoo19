from odoo import api, fields, models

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

    # Computed relations are used because a domain on a One2many widget may
    # not reliably hide already-linked historical records in the embedded list.
    attendance_morning_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Morning Attendance',
        compute='_compute_today_attendance',
    )
    attendance_afternoon_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Afternoon Attendance',
        compute='_compute_today_attendance',
    )
    attendance_night_ids = fields.One2many(
        'school.attendance', 'class_id',
        string='Night Attendance',
        compute='_compute_today_attendance',
    )

    @api.depends('attendance_ids.date', 'attendance_ids.shift')
    def _compute_today_attendance(self):
        Attendance = self.env['school.attendance']
        today = fields.Date.context_today(self)
        for classroom in self:
            common_domain = [
                ('class_id', '=', classroom.id),
                ('date', '=', today),
            ]
            classroom.attendance_morning_ids = Attendance.search(
                common_domain + [('shift', '=', 'morning')], order='student_id'
            )
            classroom.attendance_afternoon_ids = Attendance.search(
                common_domain + [('shift', '=', 'afternoon')], order='student_id'
            )
            classroom.attendance_night_ids = Attendance.search(
                common_domain + [('shift', '=', 'night')], order='student_id'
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
