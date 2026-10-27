from odoo import api, fields, models


class SchoolAttendance(models.Model):
    _name = 'school.attendance'
    _description = 'Student Attendance'
    _order = 'date desc, student_id'

    class_id = fields.Many2one(
        'school.classroom',
        string='Class',
        required=True,
        ondelete='cascade',
    )

    shift = fields.Selection(
        [
            ('morning', 'Morning'),
            ('afternoon', 'Afternoon'),
            ('night', 'Night'),
        ],
        string='Shift',
        required=True,
        default='morning',
    )

    student_id = fields.Many2one(
        'school.student',
        string='Student',
        required=True,
        ondelete='cascade',
    )

    date = fields.Date(
        string='Attendance Date',
        required=True,
        default=fields.Date.context_today,
    )

    status = fields.Selection(
        [
            ('present', 'Present'),
            ('absent', 'Absent'),
            ('late', 'Late'),
            ('excused', 'Excused'),
        ],
        string='Status',
        required=True,
        default='absent',
    )

    notes = fields.Text(string='Notes')

    _sql_constraints = [
        (
            'unique_student_attendance_date',
            'UNIQUE(student_id, date, shift)',
            'Attendance has already been recorded for this student, date, and shift.',
        ),
    ]

    @api.model
    def _cron_generate_daily_attendance(self):
        """Create today's attendance from current regular and makeup enrollments.

        A student belongs to their latest active regular enrollment shift, and
        may additionally appear in any active makeup enrollment shift. This
        allows a student to attend their regular shift and a different makeup
        shift without duplicating them in unrelated shifts.
        """
        today = fields.Date.context_today(self)
        Classroom = self.env['school.classroom'].sudo()
        Enrollment = self.env['enroll.enrollment'].sudo()
        Attendance = self.sudo()
        valid_shifts = ('morning', 'afternoon', 'night')
        active_statuses = ('approved', 'enrolled')

        classrooms = Classroom.search([('active', '=', True)])
        for classroom in classrooms:
            enrollments = Enrollment.search([
                ('class_id', '=', classroom.id),
                ('shift', 'in', list(valid_shifts)),
                ('status', 'in', list(active_statuses)),
                ('school_student_id', '!=', False),
            ], order='enrollment_date desc, id desc')

            # Keep only the newest active regular enrollment per student.
            latest_regular = {}
            makeup_by_student = {}
            for enrollment in enrollments:
                student = enrollment.school_student_id
                if not student or not student.active or student.status != 'active':
                    continue
                if enrollment.is_makeup:
                    makeup_by_student.setdefault(student.id, set()).add(enrollment.shift)
                elif student.id not in latest_regular:
                    latest_regular[student.id] = enrollment.shift

            students_by_shift = {shift: set() for shift in valid_shifts}
            for student_id, shift in latest_regular.items():
                students_by_shift[shift].add(student_id)
            for student_id, shifts in makeup_by_student.items():
                for shift in shifts:
                    students_by_shift[shift].add(student_id)

            for shift in valid_shifts:
                student_ids = students_by_shift[shift]
                if not student_ids:
                    continue
                existing_ids = set(Attendance.search([
                    ('class_id', '=', classroom.id),
                    ('shift', '=', shift),
                    ('date', '=', today),
                    ('student_id', 'in', list(student_ids)),
                ]).mapped('student_id').ids)
                missing_ids = student_ids - existing_ids
                if missing_ids:
                    Attendance.create([
                        {
                            'class_id': classroom.id,
                            'shift': shift,
                            'student_id': student_id,
                            'date': today,
                            'status': 'absent',
                        }
                        for student_id in sorted(missing_ids)
                    ])
        return True
