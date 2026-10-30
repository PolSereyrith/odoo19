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

    student_count = fields.Integer(
        string='Students',
        compute='_compute_student_count',
    )

    @api.depends('student_ids')
    def _compute_student_count(self):
        for classroom in self:
            classroom.student_count = len(classroom.student_ids)

    attendance_ids = fields.One2many(
        'school.attendance',
        'class_id',
        string='Attendance Records',
    )

    # Separate computed One2many lists keep each shift isolated while their
    # inverse methods preserve editability of inline attendance records.
    attendance_morning_ids = fields.One2many(
        'school.attendance', 'class_id', string='Morning Attendance',
        compute='_compute_today_attendance', inverse='_inverse_morning_attendance',
    )
    attendance_afternoon_ids = fields.One2many(
        'school.attendance', 'class_id', string='Afternoon Attendance',
        compute='_compute_today_attendance', inverse='_inverse_afternoon_attendance',
    )
    attendance_night_ids = fields.One2many(
        'school.attendance', 'class_id', string='Night Attendance',
        compute='_compute_today_attendance', inverse='_inverse_night_attendance',
    )

    @api.depends('attendance_ids.date', 'attendance_ids.shift', 'attendance_ids.student_id')
    def _compute_today_attendance(self):
        Attendance = self.env['school.attendance']
        today = fields.Date.context_today(self)
        for classroom in self:
            base = [('class_id', '=', classroom.id), ('date', '=', today)]
            classroom.attendance_morning_ids = Attendance.search(
                base + [('shift', '=', 'morning')], order='student_id'
            )
            classroom.attendance_afternoon_ids = Attendance.search(
                base + [('shift', '=', 'afternoon')], order='student_id'
            )
            classroom.attendance_night_ids = Attendance.search(
                base + [('shift', '=', 'night')], order='student_id'
            )

    def _inverse_morning_attendance(self):
        self._inverse_shift_attendance('morning')

    def _inverse_afternoon_attendance(self):
        self._inverse_shift_attendance('afternoon')

    def _inverse_night_attendance(self):
        self._inverse_shift_attendance('night')

    def _inverse_shift_attendance(self, shift):
        today = fields.Date.context_today(self)
        field_name = {
            'morning': 'attendance_morning_ids',
            'afternoon': 'attendance_afternoon_ids',
            'night': 'attendance_night_ids',
        }[shift]
        for classroom in self:
            for attendance in classroom[field_name]:
                values = {}
                if attendance.class_id != classroom:
                    values['class_id'] = classroom.id
                if attendance.shift != shift:
                    values['shift'] = shift
                if not attendance.date:
                    values['date'] = today
                if values:
                    attendance.write(values)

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
                ('class_id', '=', self.id),
                ('student_id', '=', student.id),
                ('date', '=', today),
                ('shift', '=', shift),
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
