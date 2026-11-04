from odoo import api, fields, models
from odoo.exceptions import UserError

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

    @api.depends('attendance_ids.class_id', 'attendance_ids.date', 'attendance_ids.shift', 'attendance_ids.student_id')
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

    notes = fields.Text(
        string='Notes',
        help='Classroom-specific reminders and internal notes.',
    )
    def action_prepare_shift_attendance(self):
        """Create today's attendance rows for students assigned to the selected shift."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        if shift not in ('morning', 'afternoon', 'night'):
            return False

        today = fields.Date.context_today(self)
        Subject = self.env['school.student.subject']

        # Regular subjects follow the student's current classroom in School
        # System; their enrollment snapshot may still contain the original class.
        regular_subjects = Subject.search([
            ('active', '=', True),
            ('is_makeup', '=', False),
            ('shift', '=', shift),
            ('student_id.class_id', '=', self.id),
        ])

        # Makeup subjects remain attached to the class selected for that makeup.
        makeup_subjects = Subject.search([
            ('active', '=', True),
            ('is_makeup', '=', True),
            ('shift', '=', shift),
            ('class_id', '=', self.id),
        ])

        students = (regular_subjects | makeup_subjects).mapped(
            'student_id'
        ).filtered(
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

    def action_open_shift_attendance(self):
        """Open today's attendance register for one classroom shift in a modal."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        shift_labels = {
            'morning': 'Morning Shift',
            'afternoon': 'Afternoon Shift',
            'night': 'Night Shift',
        }
        if shift not in shift_labels:
            raise UserError('Please choose a valid classroom shift.')

        today = fields.Date.context_today(self)
        # The Enrollment System extension prepares one row per active enrolled
        # subject. Keep the call here so the classroom card opens a populated list.
        self.with_context(attendance_shift=shift).action_prepare_shift_attendance()

        list_view = self.env.ref(
            'school_system.view_school_attendance_shift_popup_list',
            raise_if_not_found=False,
        )
        form_view = self.env.ref(
            'school_system.view_school_attendance_form',
            raise_if_not_found=False,
        )
        views = []
        if list_view:
            views.append((list_view.id, 'list'))
        if form_view:
            views.append((form_view.id, 'form'))

        action_context = dict(self.env.context)
        action_context.update({
            'default_class_id': self.id,
            'default_shift': shift,
            'default_date': today,
        })

        domain = [
            ('class_id', '=', self.id),
            ('shift', '=', shift),
            ('date', '=', today),
        ]
        Attendance = self.env['school.attendance']
        if 'student_subject_id' in Attendance._fields:
            # The integrated system stores one attendance row per enrolled subject.
            # Hide legacy student/shift-only rows so a student is listed once per
            # actual subject registration rather than alongside obsolete duplicates.
            domain.append(('student_subject_id', '!=', False))

        action = {
            'type': 'ir.actions.act_window',
            'name': f'{shift_labels[shift]} Attendance — {self.display_name}',
            'res_model': 'school.attendance',
            'view_mode': 'list,form',
            'views': views or [(False, 'list'), (False, 'form')],
            'domain': domain,
            'context': action_context,
            'target': 'new',
        }
        search_view = self.env.ref(
            'enroll_system.view_school_attendance_search_academic',
            raise_if_not_found=False,
        )
        if search_view:
            action['search_view_id'] = search_view.id
        return action

