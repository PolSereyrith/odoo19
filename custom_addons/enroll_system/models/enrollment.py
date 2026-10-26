from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

class EnrollmentEnrollment(models.Model):
    _name = 'enroll.enrollment'
    _description = 'Student Enrollment'
    _rec_name = 'name'
    _order = 'enrollment_date desc'

    name = fields.Char(
        string='Enrollment Reference',
        required=True,
        copy=False,
        readonly=True,
        default='New',
    )

    student_id = fields.Many2one(
        'enroll.student',
        string='Student',
        required=True,
        ondelete='restrict',
    )

    term_id = fields.Many2one(
        'enroll.term',
        string='Enrolling Term',
        required=True,
        ondelete='restrict',
    )

    is_makeup = fields.Boolean(
        string='Makeup',
        default=False,
        copy=False,
    )

    failed_subject_line_id = fields.Many2one(
        'school.student.score.line',
        string='Failed Subject to Retake',
        ondelete='restrict',
        domain="[('is_graded', '=', True), ('score', '<', 50), \
                ('score_id.student_id.enrollment_student_id', '=', student_id)]",
    )

    makeup_term_ids = fields.Many2many(
        'enroll.term',
        string='Terms with Failed Subjects',
        compute='_compute_makeup_term_ids',
    )

    eligible_term_ids = fields.Many2many(
        'enroll.term',
        string='Eligible Enrolling Terms',
        compute='_compute_eligible_term_ids',
    )

    school_student_id = fields.Many2one(
        'school.student',
        string='School Student',
        compute='_compute_school_student_id',
        store=True,
        index=True,
    )

    student_year_level = fields.Selection(
        related='student_id.year_level', string='Student Academic Stage', readonly=True,
    )

    term_year_level = fields.Selection(
        related='term_id.year_level',
        string='Term Year Level',
        readonly=True,
    )

    term_semester = fields.Selection(
        related='term_id.semester',
        string='Term Semester',
        readonly=True,
    )

    term_stage_display = fields.Char(
        string='Academic Stage',
        related='term_id.stage_display',
        readonly=True,
    )

    enrollment_date = fields.Date(
        string='Enrollment Date',
        required=True,
        readonly=True,
        copy=False,
        default=fields.Date.context_today,
    )

    enrollment_date_display = fields.Char(
        string='Enrollment Date', compute='_compute_enrollment_date_display',
    )

    @api.depends('enrollment_date')
    def _compute_enrollment_date_display(self):
        for record in self:
            record.enrollment_date_display = (
                record.enrollment_date.strftime('%b %d, %Y') if record.enrollment_date else ''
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

    class_id = fields.Many2one(
        'school.classroom',
        string='Class',
        ondelete='restrict',
    )

    teacher_id = fields.Many2one(
        'school.teacher',
        string='Teacher',
        readonly=True,
        ondelete='set null',
    )

    status = fields.Selection(
        [
            ('draft', 'Draft'),
            ('submitted', 'Submitted'),
            ('approved', 'Approved'),
            ('enrolled', 'Enrolled'),
            ('rejected', 'Rejected'),
            ('completed', 'Completed'),
        ],
        string='Status',
        default='draft',
        required=True,
    )

    line_ids = fields.One2many(
        'enroll.enrollment.line',
        'enrollment_id',
        string='Subjects & Schedules',
    )

    notes = fields.Text(
        string='Notes',
    )

    def init(self):
        # Backfill makeup markers for subject snapshots created before the field existed.
        self.env.cr.execute("""
            UPDATE school_student_subject AS subject
               SET is_makeup = enrollment.is_makeup
              FROM enroll_enrollment AS enrollment
             WHERE subject.enrollment_id = enrollment.id
        """)

    @api.depends('student_id', 'student_id.school_student_id')
    def _compute_school_student_id(self):
        for record in self:
            linked_id = record.student_id.school_student_id
            record.school_student_id = self.env['school.student'].browse(linked_id) if linked_id else False

    @api.onchange('class_id')
    def _onchange_class_id(self):
        for record in self:
            record.teacher_id = record.class_id.teacher_id if record.class_id else False
            if record.class_id and not record.shift:
                record.shift = 'morning'
            if record.term_id and record.shift:
                record._prepare_subject_lines()

    @api.onchange('student_id')
    def _onchange_student_id(self):
        for record in self:
            if not record.student_id:
                record.term_id = False
                record.line_ids = [(5, 0, 0)]
                continue

            if record.is_makeup:
                record._set_makeup_term_domain()
                if record.failed_subject_line_id:
                    record._set_default_makeup_term()
            else:
                term = record._get_next_term_for_student(record.student_id)
                record.term_id = term or False

            if record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()
            else:
                record.line_ids = [(5, 0, 0)]

    @api.onchange('term_id', 'shift', 'class_id', 'is_makeup', 'failed_subject_line_id')
    def _onchange_term_shift_class_or_makeup(self):
        for record in self:
            if record.is_makeup:
                record._set_makeup_term_domain()
                if record.failed_subject_line_id:
                    record._set_default_makeup_term()
            elif record.student_id and not record.term_id:
                record.term_id = record._get_next_term_for_student(record.student_id)

            if record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()
            elif not record.class_id or not record.shift or not record.term_id:
                record.line_ids = [(5, 0, 0)]

    def _get_makeup_subject(self):
        self.ensure_one()
        failed_line = self.failed_subject_line_id
        if not failed_line:
            return self.env['enroll.subject']
        snapshot = failed_line.subject_id
        subject = snapshot.enroll_subject_id if snapshot else False
        if not subject and snapshot and snapshot.subject_code:
            subject = self.env['enroll.subject'].search([
                ('code', '=', snapshot.subject_code),
                ('active', '=', True),
            ], limit=1)
        return subject or self.env['enroll.subject']

    def _get_term_for_score_line(self, line):
        """Resolve the original enrollment term for a scored subject snapshot."""
        if not line or not line.subject_id:
            return self.env['enroll.term']
        snapshot = line.subject_id
        term = snapshot.enrollment_id.term_id if snapshot.enrollment_id else False
        if not term and snapshot.term_name:
            term = self.env['enroll.term'].search([
                ('name', '=', snapshot.term_name),
            ], limit=1)
        return term or self.env['enroll.term']

    def _get_student_makeup_terms(self):
        """Terms in which this student has an unresolved failed subject."""
        self.ensure_one()
        if not self.student_id or not self.student_id.school_student_id:
            return self.env['enroll.term']
        school_student = self.env['school.student'].browse(
            self.student_id.school_student_id
        ).exists()
        if not school_student:
            return self.env['enroll.term']

        failed_lines = school_student._get_unresolved_failed_lines()
        selected_subject = self._get_makeup_subject() if self.failed_subject_line_id else self.env['enroll.subject']
        terms = self.env['enroll.term']
        for line in failed_lines:
            term = self._get_term_for_score_line(line)
            if not term:
                continue
            if selected_subject and term.year_level != selected_subject.year_level:
                continue
            terms |= term
        return terms

    @api.depends('student_id', 'student_id.school_student_id', 'is_makeup', 'failed_subject_line_id')
    def _compute_makeup_term_ids(self):
        for record in self:
            record.makeup_term_ids = record._get_student_makeup_terms() if record.is_makeup else self.env['enroll.term']


    @api.depends(
        'student_id',
        'student_id.year_level',
        'student_id.enrollment_ids.term_id',
        'student_id.enrollment_ids.term_id.start_date',
        'student_id.enrollment_ids.term_id.end_date',
        'student_id.enrollment_ids.status',
        'student_id.enrollment_ids.is_makeup',
    )
    def _compute_eligible_term_ids(self):
        for record in self:
            record.eligible_term_ids = (
                record._get_eligible_regular_terms(record.student_id)
                if record.student_id and not record.is_makeup
                else self.env['enroll.term']
            )

    def _get_eligible_regular_terms(self, student):
        """Return active regular terms not already enrolled in and after the latest regular term."""
        Term = self.env['enroll.term']
        if not student or not student.exists():
            return Term

        today = fields.Date.context_today(self)
        enrollment_domain = [
            ('student_id', '=', student.id),
            ('is_makeup', '=', False),
            ('status', '!=', 'rejected'),
            ('term_id', '!=', False),
        ]
        # When computing a form's own dropdown, don't let its current term
        # exclude itself from the available choices.
        current_id = self.id if len(self) == 1 and isinstance(self.id, int) else False
        if current_id:
            enrollment_domain.append(('id', '!=', current_id))
        regular_enrollments = self.search(enrollment_domain)
        taken_term_ids = set(regular_enrollments.mapped('term_id').ids)
        dated_enrollments = regular_enrollments.filtered(
            lambda enrollment: enrollment.term_id.start_date
        )
        latest_enrollment = max(
            dated_enrollments,
            key=lambda enrollment: (enrollment.term_id.start_date, enrollment.id),
            default=False,
        )

        domain = [
            ('active', '=', True),
            ('year_level', '<=', student.year_level),
            ('end_date', '>=', today),
        ]
        if latest_enrollment and latest_enrollment.term_id.end_date:
            domain.append(('start_date', '>', latest_enrollment.term_id.end_date))

        terms = Term.search(
            domain,
            order='start_date asc, year_level asc, semester asc, id asc',
        )
        return terms.filtered(lambda term: term.id not in taken_term_ids)

    @api.onchange('is_makeup', 'failed_subject_line_id', 'student_id')
    def _onchange_makeup_domains(self):
        self.ensure_one()
        subject = self._get_makeup_subject() if self.is_makeup else False
        class_domain = [('active', '=', True)]
        if subject:
            class_domain.append(('year_level', '=', subject.year_level))
        elif self.term_year_level:
            class_domain.append(('year_level', '=', self.term_year_level))

        if self.is_makeup:
            terms = self._get_student_makeup_terms()
            term_domain = [('id', 'in', terms.ids)]
            if self.term_id and self.term_id.id not in terms.ids:
                self.term_id = terms[:1] or False
        else:
            eligible_terms = (
                self._get_eligible_regular_terms(self.student_id)
                if self.student_id else self.env['enroll.term']
            )
            term_domain = [('id', 'in', eligible_terms.ids)]
        return {'domain': {'term_id': term_domain, 'class_id': class_domain}}

    def _set_makeup_term_domain(self):
        self.ensure_one()
        terms = self._get_student_makeup_terms()
        return {'domain': {'term_id': [('id', 'in', terms.ids)]}}

    def _set_default_makeup_term(self):
        self.ensure_one()
        if not self.is_makeup or not self.failed_subject_line_id:
            return
        terms = self._get_student_makeup_terms()
        original_term = self._get_term_for_score_line(self.failed_subject_line_id)
        if original_term and original_term in terms:
            self.term_id = original_term
        elif self.term_id not in terms:
            self.term_id = terms[:1] or False

    @api.constrains('student_id', 'term_id', 'is_makeup', 'failed_subject_line_id')
    def _check_duplicate_term(self):
        for record in self:
            if not record.student_id or not record.term_id:
                continue
            if record.is_makeup:
                if not record.failed_subject_line_id:
                    continue
                duplicate = self.search([
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('term_id', '=', record.term_id.id),
                    ('is_makeup', '=', True),
                    ('failed_subject_line_id', '=', record.failed_subject_line_id.id),
                    ('status', '!=', 'rejected'),
                ], limit=1)
                if duplicate:
                    raise ValidationError(
                        'This failed subject already has a makeup enrollment for this term.'
                    )
            else:
                duplicate = self.search([
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('term_id', '=', record.term_id.id),
                    ('is_makeup', '=', False),
                    ('status', '!=', 'rejected'),
                ], limit=1)
                if duplicate:
                    raise ValidationError(
                        'This student already has a regular enrollment for this academic term.'
                    )

    @api.constrains('student_id', 'term_id', 'class_id', 'is_makeup', 'failed_subject_line_id')
    def _check_makeup_details(self):
        for record in self:
            if not record.is_makeup:
                if record.class_id and record.term_id and record.class_id.year_level != record.term_id.year_level:
                    raise ValidationError(
                        'The selected class year must match the academic term year.'
                    )
                continue
            failed_line = record.failed_subject_line_id
            if not failed_line:
                continue
            if not failed_line.is_graded or failed_line.score >= 50:
                raise ValidationError(
                    'Only finalized subjects with scores below 50 can be retaken.'
                )
            subject = record._get_makeup_subject()
            if not subject:
                raise ValidationError(
                    'The failed subject could not be matched to an active enrollment subject.'
                )
            if record.term_id and record.term_id.year_level != subject.year_level:
                raise ValidationError(
                    'Choose an academic term matching the failed subject year level.'
                )
            if record.class_id and record.class_id.year_level != subject.year_level:
                raise ValidationError(
                    'Choose a class matching the failed subject year level.'
                )
            if failed_line.score_id.student_id.enrollment_student_id != record.student_id.id:
                raise ValidationError(
                    'The selected failed subject belongs to a different student.'
                )

    @api.constrains('student_id', 'line_ids', 'status')
    def _check_student_schedule_overlap(self):
        active_statuses = ('submitted', 'approved', 'enrolled')
        for record in self:
            if not record.student_id or record.status not in active_statuses:
                continue
            other_enrollments = self.search([
                ('id', '!=', record.id),
                ('student_id', '=', record.student_id.id),
                ('status', 'in', list(active_statuses)),
            ])
            current_slots = record.line_ids.mapped('schedule_slot_id')
            for other in other_enrollments:
                other_slots = other.line_ids.mapped('schedule_slot_id')
                for current_slot in current_slots:
                    for other_slot in other_slots:
                        if current_slot.day != other_slot.day:
                            continue
                        if (
                            current_slot.start_time < other_slot.end_time
                            and current_slot.end_time > other_slot.start_time
                        ):
                            raise ValidationError(
                                'This enrollment overlaps with another active class schedule '
                                'for the same student (%s, %s). Choose a class or shift with no conflict.'
                                % (current_slot.day, current_slot.name)
                            )

    @api.constrains('student_id')
    def _check_student_on_hold(self):
        for record in self:
            if (
                record.student_id
                and record.student_id.status == 'on_hold'
            ):
                raise ValidationError(
                    'A student who is on study hold cannot '
                    'have a new enrollment.'
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:

            # Enrollment reference
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'enroll.enrollment'
                ) or 'New'

            # Enrollment date
            if not vals.get('enrollment_date'):
                vals['enrollment_date'] = fields.Date.context_today(self)

            # Academic term: makeup enrollments use a term matching the failed subject.
            if not vals.get('term_id') and vals.get('student_id'):
                student = self.env['enroll.student'].browse(vals['student_id'])
                if student.exists() and vals.get('is_makeup') and vals.get('failed_subject_line_id'):
                    failed_line = self.env['school.student.score.line'].browse(
                        vals['failed_subject_line_id']
                    ).exists()
                    subject = failed_line.subject_id.enroll_subject_id if failed_line else False
                    if not subject and failed_line and failed_line.subject_code:
                        subject = self.env['enroll.subject'].search([
                            ('code', '=', failed_line.subject_code),
                            ('active', '=', True),
                        ], limit=1)
                    term = self.env['enroll.term']
                    if failed_line:
                        snapshot = failed_line.subject_id
                        original_term = snapshot.enrollment_id.term_id if snapshot and snapshot.enrollment_id else False
                        if not original_term and snapshot and snapshot.term_name:
                            original_term = self.env['enroll.term'].search([
                                ('name', '=', snapshot.term_name),
                            ], limit=1)
                        if original_term and (not subject or original_term.year_level == subject.year_level):
                            term = original_term
                elif student.exists():
                    term = self._get_next_term_for_student(student)
                else:
                    term = False
                if term:
                    vals['term_id'] = term.id

            # Teacher comes from Class
            if vals.get('class_id'):
                class_record = self.env['school.classroom'].browse(
                    vals['class_id']
                )

                if class_record.exists():
                    vals['teacher_id'] = (
                        class_record.teacher_id.id
                        if class_record.teacher_id
                        else False
                    )
                else:
                    vals['teacher_id'] = False
            else:
                vals['teacher_id'] = False

        records = super().create(vals_list)
        for enrollment in records:
            if (
                enrollment.status == 'draft'
                and enrollment.term_id
                and enrollment.shift
                and enrollment.class_id
                and not enrollment.line_ids
            ):
                enrollment._prepare_subject_lines()
        return records

    def write(self, vals):
        vals = dict(vals)
        if 'class_id' in vals:
            class_record = self.env['school.classroom'].browse(vals['class_id']).exists() if vals['class_id'] else False
            vals['teacher_id'] = class_record.teacher_id.id if class_record and class_record.teacher_id else False

        result = super().write(vals)

        refresh_fields = {
            'class_id', 'teacher_id', 'shift', 'term_id',
            'is_makeup', 'failed_subject_line_id',
        }
        if refresh_fields.intersection(vals):
            for enrollment in self:
                if enrollment.status in ('draft', 'submitted'):
                    enrollment._prepare_subject_lines()

        if (
            refresh_fields.intersection(vals)
            or 'line_ids' in vals
        ):
            for enrollment in self:
                student = enrollment.student_id
                if not student.school_student_id:
                    continue
                school_student = self.env['school.student'].browse(
                    student.school_student_id
                ).exists()
                if not school_student:
                    continue

                # Makeup classes are added to history; they must not replace
                # the student's primary class or teacher.
                if (
                    enrollment.status in ('approved', 'enrolled')
                    and not enrollment.is_makeup
                    and {'class_id', 'teacher_id', 'shift'}.intersection(vals)
                ):
                    school_student.with_context(
                        from_enrollment_system=True
                    ).write({
                        'class_id': enrollment.class_id.id if enrollment.class_id else False,
                        'teacher_id': enrollment.teacher_id.id if enrollment.teacher_id else False,
                    })

                if enrollment.status in ('approved', 'enrolled'):
                    enrollment._sync_subjects_to_school()

        return result

    def action_submit(self):
        for record in self:

            if record.status != 'draft':
                raise UserError(
                    'Only draft enrollments can be submitted.'
                )

            # Older form versions or incomplete inline rows may leave a line
            # without a subject. Remove those rows and rebuild from the class
            # timetable before validating or changing the enrollment status.
            incomplete_lines = record.line_ids.filtered(
                lambda line: not line.subject_id
            )
            if incomplete_lines:
                incomplete_lines.unlink()

            if record.class_id and record.term_id and record.shift and not record.line_ids:
                record._prepare_subject_lines()

            # Do not let incomplete rows pass submission, even if another
            # customization creates them after the timetable refresh.
            if not record.line_ids or any(not line.subject_id for line in record.line_ids):
                raise UserError(
                    'No complete subjects were assigned. Check that this class has an active timetable '
                    'for the selected shift and that its periods have subjects assigned.'
                )

            if record.status != 'draft':
                raise UserError(
                    'Only draft enrollments can be submitted.'
                )

            if record.student_id.status == 'on_hold':
                raise UserError(
                    'This student is currently on study hold '
                    'and cannot submit a new enrollment.'
                )

            if not record.class_id:
                raise UserError('Select a class before submitting the enrollment.')

            if not record.line_ids:
                raise UserError(
                    'No subjects were assigned from this class timetable. '
                    'Configure the class schedule and assign its subjects first.'
                )

            if record.is_makeup and not record.failed_subject_line_id:
                raise UserError('Select the failed subject this enrollment will retake.')

            if record.is_makeup:
                retake_subject = record._get_makeup_subject()
                if len(record.line_ids) != 1 or record.line_ids.subject_id != retake_subject:
                    raise UserError(
                        'A makeup enrollment must contain only the selected failed subject.'
                    )

            for line in record.line_ids:
                if not line.schedule_slot_id:
                    raise UserError('Every enrolled subject must have a class schedule.')
                if any(
                    slot.subject_id != line.subject_id
                    or slot.schedule_id.classroom_id != record.class_id
                    or slot.shift != record.shift
                    for slot in line.schedule_slot_id
                ):
                    raise UserError(
                        'The class timetable changed after these subjects were selected. '
                        'Change the class or shift and let Odoo refresh the assigned subjects.'
                    )

            record.status = 'submitted'

    def action_approve(self):
        for record in self:

            if record.status != 'submitted':
                raise UserError(
                    'Only submitted enrollments can be approved.'
                )

            record.student_id._create_school_student()

            record.status = 'approved'

    def action_enroll(self):
        for record in self:

            if record.status != 'approved':
                raise UserError(
                    'Only approved enrollments can be enrolled.'
                )

            if record.student_id.status == 'on_hold':
                raise UserError(
                    'This student is currently on study hold '
                    'and cannot be enrolled.'
                )

            # Makeup enrollments add a class-history entry without replacing
            # the student's primary/current classroom and teacher.
            if record.is_makeup:
                record.student_id._create_school_student()
            else:
                record.student_id._create_school_student(record)

            # Sync subjects and their class-specific timetable snapshots.
            record._sync_subjects_to_school()

            record.status = 'enrolled'

            if record.student_id.status in (
                    'applicant',
                    'approved',
            ):
                record.student_id.status = 'enrolled'

    def action_reject(self):
        for record in self:

            if record.status not in (
                'submitted',
                'approved',
            ):
                raise UserError(
                    'Only submitted or approved enrollments '
                    'can be rejected.'
                )

            record.status = 'rejected'

    def action_reset_to_draft(self):
        for record in self:

            if record.status != 'rejected':
                raise UserError(
                    'Only rejected enrollments can be reset to draft.'
                )

            record.status = 'draft'

    def action_complete(self):
        for record in self:

            if record.status != 'enrolled':
                raise UserError(
                    'Only enrolled records can be completed.'
                )

            if record.is_makeup:
                record.status = 'completed'
                continue

            # Year 4 Semester 2 = Graduation
            if (
                record.term_id.year_level == '4'
                and record.term_id.semester == '2'
            ):
                record.status = 'completed'
                record.student_id.status = 'graduated'
                continue

            # Only Semester 2 advances the student
            if record.term_id.semester != '2':
                raise UserError(
                    'Only a Semester 2 enrollment can be completed '
                    'and advance the student to the next year.'
                )

            current_year = int(
                record.student_id.year_level
            )

            if current_year >= 4:
                raise UserError(
                    'A Year 4 student must complete '
                    'Year 4 Semester 2 to graduate.'
                )

            record.status = 'completed'

            record.student_id.year_level = str(
                current_year + 1
            )

    def _sync_subjects_to_school(self):
        SchoolStudentSubject = self.env['school.student.subject']
        SchoolStudentScore = self.env['school.student.score']
        SchoolStudentScoreLine = self.env['school.student.score.line']

        for enrollment in self:
            school_student = self.env['school.student'].browse(
                enrollment.student_id.school_student_id
            )

            if not school_student.exists():
                raise UserError(
                    'The school student record does not exist.'
                )

            score_record = SchoolStudentScore.search(
                [
                    ('student_id', '=', school_student.id),
                ],
                limit=1,
            )

            if not score_record:
                score_record = SchoolStudentScore.create({
                    'student_id': school_student.id,
                })

            for line in enrollment.line_ids:

                if not line.subject_id:
                    continue

                schedule_display = '\n'.join(
                    line.schedule_slot_id.sorted(
                        key=lambda slot: (slot.day_order, slot.period)
                    ).mapped('name')
                )

                school_subject = SchoolStudentSubject.search(
                    [
                        ('student_id', '=', school_student.id),
                        ('enrollment_id', '=', enrollment.id),
                        ('subject_code', '=', line.subject_id.code),
                    ],
                    limit=1,
                )

                subject_values = {
                    'student_id': school_student.id,
                    'subject_code': line.subject_id.code,
                    'subject_name': line.subject_id.name,
                    'term_name': enrollment.term_id.name,
                    'schedule_display': schedule_display,
                    'enroll_subject_id': line.subject_id.id,
                    'class_id': enrollment.class_id.id if enrollment.class_id else False,
                    'shift': enrollment.shift,
                    'enrollment_id': enrollment.id,
                    'is_makeup': enrollment.is_makeup,
                    'active': True,
                }

                if school_subject:
                    school_subject.write(subject_values)
                else:
                    school_subject = SchoolStudentSubject.create(
                        subject_values
                    )

                existing_score_line = SchoolStudentScoreLine.search(
                    [
                        ('score_id', '=', score_record.id),
                        ('subject_id', '=', school_subject.id),
                    ],
                    limit=1,
                )

                if not existing_score_line:
                    SchoolStudentScoreLine.create({
                        'score_id': score_record.id,
                        'subject_id': school_subject.id,
                    })

    @api.model
    def _get_next_term_for_student(self, student):
        """Return the first currently eligible regular-enrollment term."""
        terms = self._get_eligible_regular_terms(student)
        return terms[:1]

    def _prepare_subject_lines(self):
        self.ensure_one()
        if not self.term_id or not self.shift or not self.class_id:
            self.line_ids = [(5, 0, 0)]
            return

        if self.is_makeup:
            subject = self._get_makeup_subject()
            if not subject:
                self.line_ids = [(5, 0, 0)]
                return
            if subject.year_level != self.class_id.year_level:
                self.line_ids = [(5, 0, 0)]
                return
            subjects = subject
        else:
            if self.class_id.year_level != self.term_id.year_level:
                self.line_ids = [(5, 0, 0)]
                return
            subjects = self.env['enroll.subject'].search([
                ('year_level', '=', self.term_id.year_level),
                ('active', '=', True),
            ], order='code, id')

        schedule = self.env['enroll.schedule'].search([
            ('classroom_id', '=', self.class_id.id),
            ('shift', '=', self.shift),
            ('active', '=', True),
        ], limit=1)
        if not schedule:
            # Do not silently use a shared template: the class owns its timetable.
            self.line_ids = [(5, 0, 0)]
            return

        commands = [(5, 0, 0)]
        for subject in subjects:
            slots = schedule.slot_ids.filtered(
                lambda slot: slot.subject_id == subject
            ).sorted(key=lambda slot: (slot.day_order, slot.start_time, slot.id))
            if not slots:
                continue
            commands.append((0, 0, {
                'subject_id': subject.id,
                'schedule_slot_id': [(6, 0, slots.ids)],
            }))
        self.line_ids = commands

