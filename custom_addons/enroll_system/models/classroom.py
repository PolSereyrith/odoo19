from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Year Level',
        default='1',
        required=True,
    )
    schedule_ids = fields.One2many(
        'enroll.schedule', 'classroom_id', string='Class Timetables',
    )
    enrollment_ids = fields.One2many(
        'enroll.enrollment', 'class_id', string='Enrollment Records',
    )

    @api.depends(
        'student_ids',
        'enrollment_ids.is_makeup',
        'enrollment_ids.status',
        'enrollment_ids.school_student_id',
        'enrollment_ids.student_id.school_student_id',
    )
    def _compute_student_count(self):
        """Count regular students plus distinct active make-up students.

        A make-up enrollment can place a student in a classroom without changing
        the student's primary ``school.student.class_id``. Count that placement
        for capacity display, but do not double-count a student who is already
        a regular member of the same classroom.
        """
        if not self.ids:
            return

        makeups = self.env['enroll.enrollment'].sudo().search([
            ('class_id', 'in', self.ids),
            ('is_makeup', '=', True),
            ('status', 'in', ['approved', 'enrolled']),
        ])
        makeup_student_ids_by_class = {classroom.id: set() for classroom in self}
        for enrollment in makeups:
            # ``school_student_id`` is the preferred linked profile. Fall back
            # to the enrollment student's bridge integer for older records.
            school_student_id = (
                enrollment.school_student_id.id
                or enrollment.student_id.school_student_id
            )
            if school_student_id:
                makeup_student_ids_by_class[enrollment.class_id.id].add(
                    school_student_id
                )

        for classroom in self:
            regular_student_ids = set(classroom.sudo().student_ids.ids)
            makeup_student_ids = makeup_student_ids_by_class.get(classroom.id, set())
            classroom.student_count = len(regular_student_ids | makeup_student_ids)

    @api.depends_context('uid')
    @api.depends(
        'attendance_ids.date', 'attendance_ids.status', 'attendance_ids.notes',
        'attendance_ids.student_id', 'attendance_ids.shift',
    )
    def _compute_my_attendance_ids(self):
        """Show only this student's attendance for the classroom being viewed.

        Regular and make-up attendance are both included when their attendance
        records are linked to this classroom. Opening another classroom computes
        a separate list for that classroom, preventing cross-class mixing.
        """
        student = self.env['school.student'].sudo().search(
            [('user_id', '=', self.env.uid)], limit=1,
        )
        Attendance = self.env['school.attendance']
        for classroom in self:
            if not student:
                classroom.my_attendance_ids = Attendance.browse()
                continue
            classroom.my_attendance_ids = Attendance.search(
                [
                    ('class_id', '=', classroom.id),
                    ('student_id', '=', student.id),
                ],
                order='date desc, id desc',
            )

    @api.model_create_multi
    def create(self, vals_list):
        classrooms = super().create(vals_list)
        classrooms._ensure_class_schedules()
        return classrooms

    def write(self, vals):
        is_admin = (self.env.user.has_group('base.group_system') or self.env.user.has_group('school_system.group_school_admin'))
        if not is_admin and 'teacher_id' in vals:
            raise AccessError(
                'Only administrators can change the classroom coordinator. '
                'Teachers can still edit the classrooms and timetable periods assigned to them.'
            )
        academic_structure_changed = bool({'year_level', 'major_id'}.intersection(vals))
        if academic_structure_changed and not is_admin:
            raise AccessError(
                'Only administrators can change a classroom Major or Year. '
                'Teachers can still edit the classrooms and timetable periods assigned to them.'
            )
        if academic_structure_changed:
            active = self.env['enroll.enrollment'].search_count([
                ('class_id', 'in', self.ids),
                ('is_makeup', '=', False),
                ('status', 'in', ['submitted', 'approved', 'enrolled']),
            ])
            if active:
                raise UserError(
                    'You cannot change a classroom Major or Year while regular enrollments are active. '
                    'Complete or move those enrollments first so student schedules remain consistent.'
                )
        result = super().write(vals)
        if academic_structure_changed:
            for classroom in self:
                classroom.schedule_ids.write({'year_level': classroom.year_level})
                if classroom.major_id:
                    for schedule in classroom.schedule_ids:
                        schedule.action_auto_assign_subjects()
                else:
                    classroom.schedule_ids.action_assign_unassigned_subjects()
        return result

    def _ensure_class_schedules(self):
        Schedule = self.env['enroll.schedule']
        for classroom in self:
            for shift in ('morning', 'afternoon', 'night'):
                schedule = Schedule.search([
                    ('classroom_id', '=', classroom.id),
                    ('shift', '=', shift),
                ], limit=1)
                if not schedule:
                    schedule = Schedule.create({
                        'classroom_id': classroom.id,
                        'year_level': classroom.year_level,
                        'shift': shift,
                    })
                else:
                    schedule._ensure_slots()
                    # This method also clears stale subject assignments when
                    # a classroom has no Primary Major.
                    schedule.action_assign_unassigned_subjects()
        return True


    def action_view_shift_students(self, shift):
        self.ensure_one()
        enrollments = self.env['enroll.enrollment'].search([
            ('class_id', '=', self.id),
            ('shift', '=', shift),
            ('is_makeup', '=', False),
            ('status', 'in', ('approved', 'enrolled', 'completed')),
            ('school_student_id', '!=', False),
        ])
        student_ids = enrollments.mapped('school_student_id').ids
        return {
            'type': 'ir.actions.act_window',
            'name': dict([
                ('morning', 'Morning Shift Students'),
                ('afternoon', 'Afternoon Shift Students'),
                ('night', 'Night Shift Students'),
            ]).get(shift, 'Shift Students'),
            'res_model': 'school.student',
            'view_mode': 'list,form',
            'domain': [('id', 'in', student_ids)],
            'target': 'new',
            'context': {'create': False},
        }

    def action_view_morning_students(self):
        return self.action_view_shift_students('morning')

    def action_view_afternoon_students(self):
        return self.action_view_shift_students('afternoon')

    def action_view_night_students(self):
        return self.action_view_shift_students('night')

    def action_generate_class_schedules(self):
        self._ensure_class_schedules()
        for classroom in self:
            for schedule in classroom.schedule_ids:
                schedule.action_assign_unassigned_subjects()
        return True
