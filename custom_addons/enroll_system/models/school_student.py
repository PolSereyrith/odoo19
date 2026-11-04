from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError


class SchoolStudent(models.Model):
    _inherit = 'school.student'

    @api.depends(
        'score_ids',
        'score_ids.subject_score_ids',
        'score_ids.subject_score_ids.score',
        'score_ids.subject_score_ids.is_graded',
        'score_ids.subject_score_ids.subject_id.is_makeup',
        'score_ids.subject_score_ids.subject_id.subject_code',
        'score_ids.subject_score_ids.subject_id.enroll_subject_id',
        'score_ids.subject_score_ids.subject_id.major_id',
        'score_ids.subject_score_ids.subject_id.active',
    )
    def _compute_score_line_ids(self):
        # Reuse the School System's computation with dependencies that also
        # cover the Enrollment System's subject snapshots and Major mapping.
        return super()._compute_score_line_ids()

    academic_stage_display = fields.Char(
        string='Academic Stage',
        compute='_compute_current_enrollment_summary',
    )
    enrollment_date = fields.Date(
        string='Enrollment Date',
        compute='_compute_current_enrollment_summary',
    )

    @api.depends(
        'enrollment_history_ids.status',
        'enrollment_history_ids.is_makeup',
        'enrollment_history_ids.enrollment_date',
        'enrollment_history_ids.term_id',
        'enrollment_history_ids.term_id.stage_display',
    )
    def _compute_current_enrollment_summary(self):
        for student in self:
            enrollments = student.enrollment_history_ids.filtered(
                lambda enrollment: (
                    enrollment.term_id
                    and not enrollment.is_makeup
                    and enrollment.status in ('enrolled', 'completed')
                )
            )
            if not enrollments:
                enrollments = student.enrollment_history_ids.filtered(
                    lambda enrollment: (
                        enrollment.term_id
                        and not enrollment.is_makeup
                        and enrollment.status not in ('draft', 'rejected')
                    )
                )
            latest = enrollments.sorted(
                key=lambda enrollment: (
                    enrollment.enrollment_date or date.min,
                    enrollment.id,
                ),
                reverse=True,
            )[:1]
            student.academic_stage_display = latest.term_id.stage_display if latest else False
            student.enrollment_date = latest.enrollment_date if latest else False

    enrollment_history_ids = fields.One2many(
        'enroll.enrollment', 'school_student_id', string='Class Enrollments',
    )

    major_ids = fields.Many2many(
        'enroll.major', compute='_compute_major_ids', string='Majors',
    )
    major_names = fields.Char(string='Majors', compute='_compute_major_ids')

    @api.depends('enrollment_history_ids.major_id', 'enrollment_history_ids.status', 'enrollment_history_ids.is_makeup')
    def _compute_major_ids(self):
        for student in self:
            active_enrollments = student.enrollment_history_ids.filtered(
                lambda item: not item.is_makeup and item.major_id and item.status in ('approved', 'enrolled', 'completed')
            )
            majors = active_enrollments.mapped('major_id')
            student.major_ids = majors
            student.major_names = ', '.join(majors.mapped('name'))

    shift = fields.Selection(
        [
            ('morning', 'Morning'),
            ('afternoon', 'Afternoon'),
            ('night', 'Night'),
        ],
        string='Shift',
        compute='_compute_current_shift',
        store=True,
        readonly=True,
    )

    @api.depends(
        'enrollment_history_ids.shift',
        'enrollment_history_ids.status',
        'enrollment_history_ids.is_makeup',
        'enrollment_history_ids.enrollment_date',
    )
    def _compute_current_shift(self):
        for student in self:
            regular = student.enrollment_history_ids.filtered(
                lambda enrollment: (
                    not enrollment.is_makeup
                    and enrollment.status in ('approved', 'enrolled')
                    and enrollment.shift
                )
            )
            # If the student has no active regular enrollment, retain the
            # shift from their latest completed regular enrollment.
            if not regular:
                regular = student.enrollment_history_ids.filtered(
                    lambda enrollment: (
                        not enrollment.is_makeup
                        and enrollment.status == 'completed'
                        and enrollment.shift
                    )
                )
            latest = regular.sorted(
                key=lambda enrollment: (
                    enrollment.enrollment_date or date.min,
                    enrollment.id,
                ),
                reverse=True,
            )[:1]
            student.shift = latest.shift if latest else False

    def write(self, vals):
        result = super().write(vals)
        if 'class_id' in vals and not self.env.context.get('from_enrollment_system'):
            for school_student in self:
                regular_subjects = school_student.subject_ids.filtered(
                    lambda subject: subject.active and not subject.is_makeup
                )
                if regular_subjects:
                    regular_subjects.write({'class_id': school_student.class_id.id or False})
            EnrollmentStudent = self.env['enroll.student'].sudo()
            for school_student in self.sudo():
                enrollment_student = EnrollmentStudent.search(
                    [('school_student_id', '=', school_student.id)],
                    limit=1,
                )
                if not enrollment_student and school_student.enrollment_student_id:
                    enrollment_student = EnrollmentStudent.browse(
                        school_student.enrollment_student_id
                    ).exists()
                if enrollment_student:
                    enrollment_student.write({
                        'current_class_id': school_student.class_id.id or False,
                    })
        return result
    failed_subject_count = fields.Integer(
        string='Failed Subjects', compute='_compute_failed_subject_count',
    )

    @api.depends(
        'score_ids.subject_score_ids.score',
        'score_ids.subject_score_ids.is_graded',
        'score_ids.subject_score_ids.subject_id.term_name',
        'score_ids.subject_score_ids.subject_id.enrollment_id.term_id.start_date',
    )
    def _compute_failed_subject_count(self):
        for student in self:
            student.failed_subject_count = len(student._get_unresolved_failed_lines())

    def _get_unresolved_failed_lines(self):
        """Return the latest finalized attempt for each subject when it is still below 50."""
        self.ensure_one()
        lines = self.score_line_ids.filtered(lambda line: line.is_graded)
        latest_by_subject = {}
        Term = self.env['enroll.term']
        for line in lines:
            source_subject = line.subject_id.enroll_subject_id if line.subject_id else False
            source_subject_id = source_subject.id if hasattr(source_subject, 'id') else source_subject
            key = str(source_subject_id or ('%s:%s' % (line.major_id.id if line.major_id else 0, line.subject_code or line.subject_name or line.id)))
            subject_snapshot = line.subject_id
            term = (
                subject_snapshot.enrollment_id.term_id
                if subject_snapshot and subject_snapshot.enrollment_id
                else False
            )
            if not term and subject_snapshot and subject_snapshot.term_name:
                term = Term.search([('name', '=', subject_snapshot.term_name)], limit=1)
            term_date = term.start_date if term and term.start_date else date.min
            attempt_order = (term_date, line.id)
            previous = latest_by_subject.get(key)
            if not previous or attempt_order > previous[0]:
                latest_by_subject[key] = (attempt_order, line)

        unresolved_ids = [
            line.id
            for _order, line in latest_by_subject.values()
            if line.score < 50
        ]
        return self.env['school.student.score.line'].browse(unresolved_ids)

    def action_create_makeup_enrollment(self):
        self.ensure_one()
        if not self.enrollment_student_id:
            raise UserError(
                'This school record is not linked to an Enrollment System student.'
            )
        enrollment_student = self.env['enroll.student'].browse(
            self.enrollment_student_id
        ).exists()
        if not enrollment_student:
            raise UserError('The linked enrollment student could not be found.')

        failed_lines = self._get_unresolved_failed_lines()
        if not failed_lines:
            raise UserError('This student has no finalized subjects below 50%.')

        context = {
            'default_student_id': enrollment_student.id,
            'default_is_makeup': True,
        }
        available_majors = failed_lines.mapped('major_id').filtered(lambda major: major)
        # If this student has make-up failures in only one Major, preselect it.
        # For multiple Majors, let the user choose one Major first; the failed
        # subject selector is then limited to that Major.
        if len(available_majors) == 1:
            context['default_major_id'] = available_majors.id
        if len(failed_lines) == 1:
            context['default_failed_subject_line_id'] = failed_lines.id
            context['default_failed_subject_line_ids'] = [(6, 0, failed_lines.ids)]

        return {
            'type': 'ir.actions.act_window',
            'name': 'Makeup Subject Enrollment',
            'res_model': 'enroll.enrollment',
            'view_mode': 'form',
            'target': 'current',
            'context': context,
        }


class SchoolStudentSubject(models.Model):
    _inherit = 'school.student.subject'

    enroll_subject_id = fields.Many2one(
        'enroll.subject', string='Source Subject', ondelete='set null',
    )
    class_id = fields.Many2one('school.classroom', string='Class', ondelete='set null')
    shift = fields.Selection(
        [('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night')],
        string='Shift',
    )
    enrollment_id = fields.Many2one(
        'enroll.enrollment', string='Enrollment', ondelete='set null',
    )



class SchoolStudentSubject(models.Model):
    _inherit = 'school.student.subject'

    major_id = fields.Many2one(
        'enroll.major', string='Major', related='enroll_subject_id.major_id',
        store=True, readonly=True, index=True,
    )
    teacher_id = fields.Many2one('school.teacher', string='Subject Teacher', ondelete='set null')
    attendance_ids = fields.One2many(
        'school.attendance', 'student_subject_id', string='Attendance',
    )


class SchoolAttendance(models.Model):
    _inherit = 'school.attendance'

    student_subject_id = fields.Many2one(
        'school.student.subject', string='Enrolled Subject',
        ondelete='set null', index=True,
    )
    subject_id = fields.Many2one(
        related='student_subject_id.enroll_subject_id', store=True,
        readonly=True, string='Subject', index=True,
    )
    subject_name = fields.Char(
        related='student_subject_id.subject_name', store=True,
        readonly=True, string='Subject Name',
    )
    teacher_id = fields.Many2one(
        related='student_subject_id.teacher_id', store=True, readonly=True,
        string='Subject Teacher', index=True,
    )
    major_id = fields.Many2one(
        related='student_subject_id.major_id', store=True,
        readonly=True, string='Major', index=True,
    )

    def init(self):
        # Attendance used to be unique only per student/date/shift. The new
        # model records attendance per enrolled subject, so replace that key.
        self.env.cr.execute(
            'ALTER TABLE school_attendance DROP CONSTRAINT IF EXISTS school_attendance_unique_student_attendance_date'
        )
        self.env.cr.execute(
            'DROP INDEX IF EXISTS school_attendance_unique_student_attendance_date'
        )
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS school_attendance_subject_day_unique
                ON school_attendance (student_subject_id, date)
             WHERE student_subject_id IS NOT NULL
        """)

    @api.model
    def _cron_generate_daily_attendance(self):
        """Generate attendance per active enrolled subject for each class/shift."""
        today = fields.Date.context_today(self)
        valid_shifts = ('morning', 'afternoon', 'night')
        # Reconcile subject snapshots first so both scores and attendance cover
        # every active subject in each student's current Major/year.
        self.env['enroll.enrollment'].sudo()._sync_active_school_subject_snapshots()
        Snapshot = self.env['school.student.subject'].sudo()
        Attendance = self.sudo()
        snapshots = Snapshot.search([
            ('active', '=', True),
            ('shift', 'in', list(valid_shifts)),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
        ])
        for snapshot in snapshots:
            student = snapshot.student_id
            # Each subject snapshot carries its own Major class and shift.
            # Manual changes to the School System Current Class synchronize all
            # active regular snapshots; Makeup remains independently assigned.
            classroom = snapshot.class_id or (student.class_id if not snapshot.is_makeup else False)
            if not classroom or not snapshot.shift:
                continue
            existing = Attendance.search([
                ('student_subject_id', '=', snapshot.id),
                ('date', '=', today),
            ], limit=1)
            values = {
                'class_id': classroom.id,
                'shift': snapshot.shift,
                'student_id': student.id,
                'student_subject_id': snapshot.id,
            }
            if existing:
                changes = {}
                for key, value in values.items():
                    current = existing[key]
                    current_value = current.id if hasattr(current, 'id') else current
                    if current_value != value:
                        changes[key] = value
                if changes:
                    # Preserve attendance status and staff notes.
                    existing.write(changes)
            else:
                Attendance.create({**values, 'date': today, 'status': 'absent'})
        return True


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    def action_prepare_shift_attendance(self):
        """Prepare today's attendance separately for every subject in a shift."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        if shift not in ('morning', 'afternoon', 'night'):
            return False
        today = fields.Date.context_today(self)
        self.env['enroll.enrollment'].sudo()._sync_active_school_subject_snapshots(
            classroom=self, shift=shift,
        )
        snapshots = self.env['school.student.subject'].search([
            ('active', '=', True),
            ('shift', '=', shift),
            ('class_id', '=', self.id),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
        ])
        Attendance = self.env['school.attendance']
        for snapshot in snapshots:
            existing = Attendance.search([
                ('student_subject_id', '=', snapshot.id),
                ('date', '=', today),
            ], limit=1)
            values = {
                'class_id': self.id,
                'shift': shift,
                'student_id': snapshot.student_id.id,
                'student_subject_id': snapshot.id,
            }
            if existing:
                changes = {}
                for key, value in values.items():
                    current = existing[key]
                    current_value = current.id if hasattr(current, 'id') else current
                    if current_value != value:
                        changes[key] = value
                if changes:
                    existing.write(changes)
            else:
                Attendance.create({**values, 'date': today, 'status': 'absent'})
        return {'type': 'ir.actions.client', 'tag': 'reload'}


class SchoolStudentScoreLine(models.Model):
    _inherit = 'school.student.score.line'

    enroll_subject_id = fields.Many2one(
        related='subject_id.enroll_subject_id', store=True, readonly=True,
        string='Source Subject', index=True,
    )
    major_id = fields.Many2one(
        related='subject_id.major_id', store=True, readonly=True,
        string='Major', index=True,
    )
    teacher_id = fields.Many2one(
        related='subject_id.teacher_id', store=True, readonly=True,
        string='Teacher', index=True,
    )
    class_id = fields.Many2one(
        related='subject_id.class_id', store=True, readonly=True,
        string='Class', index=True,
    )
    shift = fields.Selection(
        related='subject_id.shift', store=True, readonly=True,
        string='Shift',
    )
