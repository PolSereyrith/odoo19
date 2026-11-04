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

    @api.model
    def _cron_generate_daily_attendance(self):
        """Create today's attendance using the current School System class.

        For regular enrollments, school.student.class_id is authoritative.
        The enrollment's original class is deliberately not rewritten. Makeup
        attendance continues to use the class selected on its makeup enrollment.
        """
        today = fields.Date.context_today(self)
        Classroom = self.env['school.classroom'].sudo()
        Enrollment = self.env['enroll.enrollment'].sudo()
        Attendance = self.sudo()
        valid_shifts = ('morning', 'afternoon', 'night')
        active_statuses = ('approved', 'enrolled')

        classrooms = Classroom.search([('active', '=', True)])
        classroom_ids = set(classrooms.ids)
        students_by_class_shift = {}

        enrollments = Enrollment.search([
            ('shift', 'in', list(valid_shifts)),
            ('status', 'in', list(active_statuses)),
            ('school_student_id', '!=', False),
        ], order='enrollment_date desc, id desc')

        # The search is globally ordered, so the first eligible regular
        # enrollment encountered is the latest regular shift for that student.
        latest_regular_student_ids = set()
        for enrollment in enrollments:
            student = enrollment.school_student_id
            if (
                not student
                or not student.active
                or student.status != 'active'
                or enrollment.shift not in valid_shifts
            ):
                continue

            if enrollment.is_makeup:
                # Makeup attendance belongs to the makeup enrollment's class,
                # independently of the student's regular classroom.
                target_class_id = enrollment.class_id.id
            else:
                if student.id in latest_regular_student_ids:
                    continue
                latest_regular_student_ids.add(student.id)
                # Always use the class currently selected on the School Student.
                target_class_id = student.class_id.id

            if not target_class_id or target_class_id not in classroom_ids:
                continue

            key = (target_class_id, enrollment.shift)
            students_by_class_shift.setdefault(key, set()).add(student.id)

        for classroom in classrooms:
            for shift in valid_shifts:
                student_ids = students_by_class_shift.get((classroom.id, shift), set())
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
