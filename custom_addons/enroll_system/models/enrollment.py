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
        string='Academic Term',
        required=True,
        readonly=True,
        ondelete='restrict',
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

    enrollment_date = fields.Date(
        string='Enrollment Date',
        required=True,
        readonly=True,
        copy=False,
        default=fields.Date.context_today,
    )

    shift = fields.Selection(
        [
            ('morning', 'Morning'),
            ('afternoon', 'Afternoon'),
            ('night', 'Night'),
        ],
        string='Shift',
        required=True,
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

    total_credits = fields.Float(
        string='Total Credits',
        compute='_compute_total_credits',
        store=True,
    )

    notes = fields.Text(
        string='Notes',
    )

    # ---------------------------------------------------------
    # ONCHANGE
    # ---------------------------------------------------------

    @api.onchange('class_id')
    def _onchange_class_id(self):
        if self.class_id:
            self.teacher_id = self.class_id.teacher_id
        else:
            self.teacher_id = False

    @api.onchange('student_id')
    def _onchange_student_id(self):
        if not self.student_id:
            self.term_id = False
            self.line_ids = [(5, 0, 0)]
            return

        term = self._get_next_term_for_student(
            self.student_id
        )

        self.term_id = term or False

        if self.term_id and self.shift:
            self._prepare_subject_lines()
        else:
            self.line_ids = [(5, 0, 0)]

    @api.onchange('term_id', 'shift')
    def _onchange_term_or_shift(self):
        if self.term_id and self.shift:
            self._prepare_subject_lines()
        else:
            self.line_ids = [(5, 0, 0)]

    # ---------------------------------------------------------
    # COMPUTE
    # ---------------------------------------------------------

    @api.depends('line_ids.credit')
    def _compute_total_credits(self):
        for record in self:
            record.total_credits = sum(
                record.line_ids.mapped('credit')
            )

    # ---------------------------------------------------------
    # CONSTRAINTS
    # ---------------------------------------------------------

    @api.constrains('student_id', 'term_id')
    def _check_duplicate_term(self):
        for record in self:
            if not record.student_id or not record.term_id:
                continue

            duplicate = self.search(
                [
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('term_id', '=', record.term_id.id),
                    ('status', '!=', 'rejected'),
                ],
                limit=1,
            )

            if duplicate:
                raise ValidationError(
                    'This student already has an enrollment '
                    'for this academic term.'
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

    # ---------------------------------------------------------
    # CREATE
    # ---------------------------------------------------------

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

            # Academic term
            if not vals.get('term_id') and vals.get('student_id'):
                student = self.env['enroll.student'].browse(
                    vals['student_id']
                )

                if student.exists():
                    term = self._get_next_term_for_student(
                        student
                    )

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

        return super().create(vals_list)

    # ---------------------------------------------------------
    # WRITE
    # ---------------------------------------------------------

    def write(self, vals):
        # ---------------------------------------------------------
        # Keep Teacher synchronized with Class
        # ---------------------------------------------------------

        if 'class_id' in vals:
            if vals['class_id']:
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

        # ---------------------------------------------------------
        # Save enrollment
        # ---------------------------------------------------------

        result = super().write(vals)

        # ---------------------------------------------------------
        # Shift changed
        # Regenerate subjects + schedules
        # ---------------------------------------------------------

        if 'shift' in vals:
            for enrollment in self:
                if enrollment.term_id and enrollment.shift:
                    enrollment._prepare_subject_lines()

        # ---------------------------------------------------------
        # Synchronize Class + Teacher + Subjects to School
        # ---------------------------------------------------------

        if (
                'class_id' in vals
                or 'teacher_id' in vals
                or 'shift' in vals
                or 'line_ids' in vals
        ):
            for enrollment in self:

                student = enrollment.student_id

                if not student.school_student_id:
                    continue

                school_student = self.env['school.student'].browse(
                    student.school_student_id
                )

                if not school_student.exists():
                    continue

                # Sync Class + Teacher
                school_student.with_context(
                    from_enrollment_system=True
                ).write({
                    'class_id': (
                        enrollment.class_id.id
                        if enrollment.class_id
                        else False
                    ),
                    'teacher_id': (
                        enrollment.teacher_id.id
                        if enrollment.teacher_id
                        else False
                    ),
                })

                # Sync Subjects + Schedules
                enrollment._sync_subjects_to_school()

        return result

    def action_submit(self):
        for record in self:

            if record.status != 'draft':
                raise UserError(
                    'Only draft enrollments can be submitted.'
                )

            if record.student_id.status == 'on_hold':
                raise UserError(
                    'This student is currently on study hold '
                    'and cannot submit a new enrollment.'
                )

            if not record.line_ids:
                raise UserError(
                    'You must add at least one subject '
                    'before submitting the enrollment.'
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

            # Create/update school student including class + teacher
            record.student_id._create_school_student(record)

            # Sync subjects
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

    # ---------------------------------------------------------
    # SUBJECT SYNC
    # ---------------------------------------------------------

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

            # ---------------------------------------------------------
            # ONE score record per student
            # ---------------------------------------------------------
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

            # ---------------------------------------------------------
            # Sync every enrolled subject
            # ---------------------------------------------------------
            for line in enrollment.line_ids:

                if not line.subject_id:
                    continue

                schedule_display = '\n'.join(
                    line.schedule_slot_id.sorted(
                        key=lambda slot: (slot.day_order, slot.period)
                    ).mapped('name')
                )

                # -----------------------------------------------------
                # Find existing school subject for this student + term
                # -----------------------------------------------------
                school_subject = SchoolStudentSubject.search(
                    [
                        ('student_id', '=', school_student.id),
                        ('subject_code', '=', line.subject_id.code),
                        ('term_name', '=', enrollment.term_id.name),
                    ],
                    limit=1,
                )

                subject_values = {
                    'student_id': school_student.id,
                    'subject_code': line.subject_id.code,
                    'subject_name': line.subject_id.name,
                    'credit': line.subject_id.credit,
                    'term_name': enrollment.term_id.name,
                    'schedule_display': schedule_display,
                    'active': True,
                }

                if school_subject:
                    school_subject.write(subject_values)
                else:
                    school_subject = SchoolStudentSubject.create(
                        subject_values
                    )

                # -----------------------------------------------------
                # Create ONE score line for this subject
                # -----------------------------------------------------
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

    # ---------------------------------------------------------
    # TERM SELECTION
    # ---------------------------------------------------------

    @api.model
    def _get_next_term_for_student(self, student):
        Term = self.env['enroll.term']

        today = fields.Date.context_today(self)

        last_enrollment = self.search(
            [
                ('student_id', '=', student.id),
                ('status', '!=', 'rejected'),
            ],
            order='enrollment_date desc, id desc',
            limit=1,
        )

        if last_enrollment:
            current_year = student.year_level

            next_term = Term.search(
                [
                    ('year_level', '=', current_year),
                    (
                        'start_date',
                        '>',
                        last_enrollment.term_id.end_date,
                    ),
                    ('active', '=', True),
                ],
                order='start_date asc',
                limit=1,
            )

            if next_term:
                return next_term

        current_term = Term.get_current_term(
            student.year_level
        )

        if current_term:
            return current_term

        next_term = Term.search(
            [
                ('year_level', '=', student.year_level),
                ('start_date', '>', today),
                ('active', '=', True),
            ],
            order='start_date asc',
            limit=1,
        )

        if next_term:
            return next_term

        return False

    # ---------------------------------------------------------
    # AUTOMATIC SUBJECT + SCHEDULE ASSIGNMENT
    # ---------------------------------------------------------

    def _prepare_subject_lines(self):
        self.ensure_one()

        if not self.term_id or not self.shift:
            return

        year_level = self.term_id.year_level

        subjects = self.env['enroll.subject'].search(
            [
                ('year_level', '=', year_level),
                ('active', '=', True),
            ],
            order='code, id',
            limit=4,
        )

        if not subjects:
            self.line_ids = [(5, 0, 0)]
            return

        Slot = self.env['enroll.schedule.slot']

        commands = [(5, 0, 0)]

        for subject in subjects:

            schedule_slots = Slot.search(
                [
                    ('year_level', '=', year_level),
                    ('shift', '=', self.shift),
                    ('subject_id', '=', subject.id),
                ],
                order='day_order, period, id',
            )

            if not schedule_slots:
                continue

            commands.append(
                (
                    0,
                    0,
                    {
                        'subject_id': subject.id,
                        'schedule_slot_id': [
                            (6, 0, schedule_slots.ids)
                        ],
                    },
                )
            )

        self.line_ids = commands
