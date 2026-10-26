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
        """Ensure today's attendance row exists for every assigned student and shift.

        This is safe to run repeatedly: it only creates missing rows and never
        overwrites a status already configured by a user.
        """
        today = fields.Date.context_today(self)
        Classroom = self.env['school.classroom'].sudo()
        Subject = self.env['school.student.subject'].sudo()
        Attendance = self.sudo()

        classrooms = Classroom.search([('active', '=', True)])
        for classroom in classrooms:
            assignments = Subject.search([
                ('class_id', '=', classroom.id),
                ('shift', 'in', ['morning', 'afternoon', 'night']),
            ])
            students_by_shift = {}
            for assignment in assignments:
                student = assignment.student_id
                if not student or not student.active or student.status != 'active':
                    continue
                students_by_shift.setdefault(assignment.shift, set()).add(student.id)

            for shift in ('morning', 'afternoon', 'night'):
                student_ids = students_by_shift.get(shift, set())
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
