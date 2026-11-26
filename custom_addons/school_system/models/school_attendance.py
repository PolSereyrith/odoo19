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
        """Create today's base attendance rows from active subject snapshots.

        This implementation deliberately depends only on School System models.
        The Enrollment System overrides it with subject-level attendance when
        that optional module is installed.
        """
        today = fields.Date.context_today(self)
        valid_shifts = ('morning', 'afternoon', 'night')
        Snapshot = self.env['school.student.subject'].sudo()
        Attendance = self.sudo()

        snapshots = Snapshot.search([
            ('active', '=', True),
            ('shift', 'in', list(valid_shifts)),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
        ])
        students_by_class_shift = {}
        for snapshot in snapshots:
            student = snapshot.student_id
            classroom = snapshot.class_id or (
                student.class_id if not snapshot.is_makeup else False
            )
            if not classroom or not classroom.active or not snapshot.shift:
                continue
            key = (classroom.id, snapshot.shift)
            students_by_class_shift.setdefault(key, set()).add(student.id)

        if not students_by_class_shift:
            return True

        class_ids = sorted({key[0] for key in students_by_class_shift})
        student_ids = sorted({
            student_id
            for ids in students_by_class_shift.values()
            for student_id in ids
        })
        existing = Attendance.search([
            ('date', '=', today),
            ('class_id', 'in', class_ids),
            ('student_id', 'in', student_ids),
            ('shift', 'in', list(valid_shifts)),
        ])
        existing_keys = {
            (record.class_id.id, record.shift, record.student_id.id)
            for record in existing
        }

        create_values = []
        for (class_id, shift), current_student_ids in students_by_class_shift.items():
            for student_id in sorted(current_student_ids):
                key = (class_id, shift, student_id)
                if key in existing_keys:
                    continue
                create_values.append({
                    'class_id': class_id,
                    'shift': shift,
                    'student_id': student_id,
                    'date': today,
                    'status': 'absent',
                })
        if create_values:
            Attendance.create(create_values)
        return True
