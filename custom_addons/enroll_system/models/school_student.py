from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError


class ResUsers(models.Model):
    _inherit = 'res.users'

    school_makeup_class_ids = fields.Many2many(
        'school.classroom',
        string='Student Make-up Classes',
        compute='_compute_school_makeup_scope',
        compute_sudo=True,
    )
    school_makeup_schedule_ids = fields.Many2many(
        'enroll.schedule',
        string='Student Make-up Timetables',
        compute='_compute_school_makeup_scope',
        compute_sudo=True,
    )

    @api.depends(
        'school_student_id',
        'school_student_id.enrollment_history_ids',
        'school_student_id.enrollment_history_ids.status',
        'school_student_id.enrollment_history_ids.is_makeup',
        'school_student_id.enrollment_history_ids.class_id',
        'school_student_id.enrollment_history_ids.shift',
    )
    def _compute_school_makeup_scope(self):
        """Expose only classes/timetables belonging to this student's make-up enrollments.

        Read the enrollment records as the source of truth rather than relying
        on subject snapshots being present already. Class history remains
        available for old attendance records; current timetable access is
        limited to approved/enrolled make-up registrations.
        """
        Student = self.env['school.student'].sudo()
        Enrollment = self.env['enroll.enrollment'].sudo()
        Schedule = self.env['enroll.schedule'].sudo()
        students = Student.search([('user_id', 'in', self.ids)])
        # Use the source link on enroll.student instead of the stored bridge
        # field on enroll.enrollment; this also handles older rows whose bridge
        # has not yet been recomputed after the school profile was linked.
        enrollments = Enrollment.search([
            ('student_id.school_student_id', 'in', students.ids),
            ('is_makeup', '=', True),
            ('status', 'in', ['approved', 'enrolled', 'completed']),
            ('class_id', '!=', False),
            ('shift', '!=', False),
        ]) if students else Enrollment.browse()

        classes_by_user = {user.id: set() for user in self}
        active_pairs_by_user = {user.id: set() for user in self}
        student_user_ids = {
            student.id: student.user_id.id for student in students if student.user_id
        }
        for enrollment in enrollments:
            linked_school_student_id = enrollment.student_id.school_student_id
            user_id = student_user_ids.get(linked_school_student_id)
            if not user_id or user_id not in classes_by_user:
                continue
            classes_by_user[user_id].add(enrollment.class_id.id)
            if enrollment.status in ('approved', 'enrolled'):
                active_pairs_by_user[user_id].add(
                    (enrollment.class_id.id, enrollment.shift)
                )

        for user in self:
            schedules = Schedule.browse()
            for class_id, shift in active_pairs_by_user.get(user.id, set()):
                schedules |= Schedule.search([
                    ('classroom_id', '=', class_id),
                    ('shift', '=', shift),
                    ('active', '=', True),
                ])
            user.school_makeup_class_ids = [(6, 0, sorted(classes_by_user.get(user.id, set())))]
            user.school_makeup_schedule_ids = schedules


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

    profile_payment_status = fields.Selection(
        [('paid', 'Paid'), ('due', 'Payment Due')],
        string='Next Term Payment',
        compute='_compute_profile_payment_status',
        compute_sudo=True,
        help=(
            'Shows Payment Due after the current enrolled term ends when the '
            'student has no Enrolled or Completed record for the next term.'
        ),
    )

    @api.depends(
        'enrollment_history_ids',
        'enrollment_history_ids.status',
        'enrollment_history_ids.is_makeup',
        'enrollment_history_ids.major_id',
        'enrollment_history_ids.major_id.duration_years',
        'enrollment_history_ids.enroll_duration',
        'enrollment_history_ids.payment_method',
        'enrollment_history_ids.payment_confirmed',
        'enrollment_history_ids.term_id',
        'enrollment_history_ids.term_id.start_date',
        'enrollment_history_ids.term_id.end_date',
        'enrollment_history_ids.term_id.academic_year',
        'enrollment_history_ids.term_id.year_level',
        'enrollment_history_ids.term_id.semester',
    )
    def _compute_profile_payment_status(self):
        """Flag an unpaid next term after the student's covered term ends.

        An administrator-confirmed cash/bank receipt is accepted when no tuition
        invoice is linked. When a non-book tuition invoice is linked to the
        enrollment, its posted Accounting payment_state must be 'paid'.
        """
        Enrollment = self.env['enroll.enrollment'].sudo()
        Term = self.env['enroll.term'].sudo().with_context(active_test=False)
        today = fields.Date.context_today(self)

        for student in self:
            is_due = False
            current_enrollments = Enrollment.search([
                ('school_student_id', '=', student.id),
                ('is_makeup', '=', False),
                ('status', 'in', ['enrolled', 'completed']),
                ('term_id', '!=', False),
                ('major_id', '!=', False),
            ])

            for major in current_enrollments.mapped('major_id'):
                records = current_enrollments.filtered(
                    lambda item: item.major_id == major and item.term_id
                )
                latest = max(
                    records,
                    key=lambda item: (
                        item.term_id.start_date or date.min,
                        item.enrollment_date or date.min,
                        item.id,
                    ),
                    default=False,
                )
                if not latest:
                    continue

                term = latest.term_id
                coverage_end = term.end_date
                try:
                    target_year = int(term.year_level)
                except (TypeError, ValueError):
                    continue

                if term.semester == '2':
                    target_year += 1
                elif latest.enroll_duration == 'full_year' and term.semester == '1':
                    # One Year covers Semester 2; use its configured end date.
                    semester_two = Term.search([
                        ('academic_year', '=', term.academic_year),
                        ('year_level', '=', term.year_level),
                        ('semester', '=', '2'),
                    ], order='start_date asc, id asc', limit=1)
                    if not semester_two or not semester_two.end_date:
                        # Do not invent a coverage end when Semester 2 is not configured.
                        continue
                    coverage_end = semester_two.end_date
                    target_year += 1

                if not coverage_end or today <= coverage_end:
                    continue
                if target_year > (major.duration_years or 4):
                    continue

                if term.semester == '1' and latest.enroll_duration != 'full_year':
                    next_domain = [
                        ('active', '=', True),
                        ('academic_year', '=', term.academic_year),
                        ('year_level', '=', term.year_level),
                        ('semester', '=', '2'),
                        ('start_date', '>', coverage_end),
                    ]
                else:
                    next_domain = [
                        ('active', '=', True),
                        ('year_level', '=', str(target_year)),
                        ('semester', '=', '1'),
                        ('start_date', '>', coverage_end),
                    ]

                next_term = Term.search(
                    next_domain,
                    order='start_date asc, academic_year asc, id asc',
                    limit=1,
                )
                if not next_term:
                    # No next term is configured, so no due date can be inferred.
                    continue

                paid_next = Enrollment.search([
                    ('school_student_id', '=', student.id),
                    ('major_id', '=', major.id),
                    ('term_id', '=', next_term.id),
                    ('is_makeup', '=', False),
                    ('status', 'in', ['approved', 'enrolled', 'completed']),
                ], order='id desc', limit=1)
                payment_is_confirmed = False
                if paid_next:
                    # Book invoices are intentionally excluded: they do not settle
                    # tuition. A linked non-book customer invoice is authoritative.
                    tuition_invoices = self.env['account.move'].sudo().search([
                        ('enroll_enrollment_id', '=', paid_next.id),
                        ('move_type', '=', 'out_invoice'),
                        ('is_enrollment_book_invoice', '=', False),
                        ('state', '!=', 'cancel'),
                    ])
                    if tuition_invoices:
                        payment_is_confirmed = all(
                            invoice.state == 'posted' and invoice.payment_state == 'paid'
                            for invoice in tuition_invoices
                        )
                    else:
                        payment_is_confirmed = bool(
                            paid_next.payment_method and paid_next.payment_confirmed
                        )
                if not payment_is_confirmed:
                    is_due = True
                    break

            student.profile_payment_status = 'due' if is_due else 'paid'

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
    def _get_today_scheduled_subjects_by_class_shift(self, today=None):
        """Return subject IDs assigned to each class/shift on today's weekday.

        Attendance is generated from the class timetable, not from every
        subject in a student's curriculum. Weekends have no scheduled subjects
        because the timetable currently defines Monday through Friday only.
        """
        today = today or fields.Date.context_today(self)
        weekday_keys = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday')
        if today.weekday() >= len(weekday_keys):
            return {}

        slots = self.env['enroll.schedule.slot'].sudo().search([
            ('day', '=', weekday_keys[today.weekday()]),
            ('schedule_id.active', '=', True),
            ('schedule_id.classroom_id.active', '=', True),
            ('subject_id', '!=', False),
            ('subject_id.active', '=', True),
        ])
        scheduled = {}
        for slot in slots:
            schedule = slot.schedule_id
            classroom = schedule.classroom_id
            if not classroom or not schedule.shift or not slot.subject_id:
                continue
            key = (classroom.id, schedule.shift)
            scheduled.setdefault(key, set()).add(slot.subject_id.id)
        return scheduled

    def _ensure_today_attendance_for_snapshots(self, snapshots, today=None):
        """Create records only for subjects scheduled today for that class/shift.

        Existing status and notes are never overwritten. The selected subject
        snapshots must match an active timetable slot for the current weekday;
        all other curriculum subjects are deliberately skipped.
        """
        today = today or fields.Date.context_today(self)
        scheduled_subjects = self._get_today_scheduled_subjects_by_class_shift(today)
        if not scheduled_subjects:
            return 0

        eligible_snapshots = []
        for snapshot in snapshots:
            if not snapshot.active or not snapshot.shift:
                continue
            student = snapshot.student_id
            if not student or not student.active or student.status != 'active':
                continue
            if snapshot.enrollment_id and snapshot.enrollment_id.status not in ('approved', 'enrolled'):
                continue

            classroom = snapshot.class_id or (
                student.class_id if not snapshot.is_makeup else False
            )
            subject = snapshot.enroll_subject_id
            if not classroom or not subject:
                continue
            todays_subject_ids = scheduled_subjects.get((classroom.id, snapshot.shift), set())
            if subject.id not in todays_subject_ids:
                continue
            eligible_snapshots.append(snapshot)

        snapshots = self.env['school.student.subject'].browse(
            [item.id for item in eligible_snapshots]
        )
        if not snapshots:
            return 0

        Attendance = self.sudo()
        existing = Attendance.search([
            ('student_subject_id', 'in', snapshots.ids),
            ('date', '=', today),
        ])
        existing_by_snapshot = {
            record.student_subject_id.id: record
            for record in existing if record.student_subject_id
        }
        create_values = []
        for snapshot in snapshots:
            student = snapshot.student_id
            classroom = snapshot.class_id or (
                student.class_id if not snapshot.is_makeup else False
            )
            if not classroom:
                continue

            values = {
                'class_id': classroom.id,
                'shift': snapshot.shift,
                'student_id': student.id,
                'student_subject_id': snapshot.id,
            }
            current = existing_by_snapshot.get(snapshot.id)
            if current:
                changes = {}
                for field_name, value in values.items():
                    current_value = current[field_name]
                    current_value = current_value.id if hasattr(current_value, 'id') else current_value
                    if current_value != value:
                        changes[field_name] = value
                if changes:
                    current.write(changes)
            else:
                create_values.append({**values, 'date': today, 'status': 'absent'})

        if create_values:
            Attendance.create(create_values)
        return len(create_values)

    @api.model
    def _cron_generate_daily_attendance(self):
        """Synchronize active enrollments, then generate today's subject attendance."""
        today = fields.Date.context_today(self)
        valid_shifts = ('morning', 'afternoon', 'night')
        # Make-up registrations have their own class/shift. Reconcile snapshots
        # before generation so a valid make-up enrollment is not skipped just
        # because its snapshot has not yet been refreshed by a classroom action.
        self.env['enroll.enrollment'].sudo()._sync_active_school_subject_snapshots()
        snapshots = self.env['school.student.subject'].sudo().search([
            ('active', '=', True),
            ('shift', 'in', list(valid_shifts)),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
        ])
        self._ensure_today_attendance_for_snapshots(snapshots, today=today)
        return True



class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    def action_prepare_shift_attendance(self):
        """Prepare today's per-subject attendance records for one class/shift."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        if shift not in ('morning', 'afternoon', 'night'):
            return False

        today = fields.Date.context_today(self)
        self.env['enroll.enrollment'].sudo()._sync_active_school_subject_snapshots(
            classroom=self, shift=shift,
        )
        snapshot_domain = [
            ('active', '=', True),
            ('shift', '=', shift),
            ('class_id', '=', self.id),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
        ]
        attendance_subject_id = self.env.context.get('attendance_subject_id')
        if attendance_subject_id:
            snapshot_domain.append(('enroll_subject_id', '=', attendance_subject_id))
        snapshots = self.env['school.student.subject'].sudo().search(snapshot_domain)
        self.env['school.attendance']._ensure_today_attendance_for_snapshots(
            snapshots, today=today,
        )
        return {'type': 'ir.actions.client', 'tag': 'reload'}



class SchoolStudentScoreLine(models.Model):
    _inherit = 'school.student.score.line'

    enroll_subject_id = fields.Many2one(
        related='subject_id.enroll_subject_id', store=True, readonly=True,
        string='Source Subject', index=True,
    )
    year_level = fields.Selection(
        related='enroll_subject_id.year_level', store=True, readonly=True,
        string='Year', index=True,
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
