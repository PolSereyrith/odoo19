import secrets

from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .email_validation import ensure_unique_school_email, normalize_school_email

class SchoolStudent(models.Model):
    _name = 'school.student'
    _inherit = ['image.mixin']
    _description = 'School Student'
    _rec_name = 'name'
    _order = 'student_id'

    school_student_id = fields.Integer(
        string='School Student Record ID',
        readonly=True,
        copy=False,
    )

    _sql_constraints = [
        (
            'unique_student_id',
            'unique(student_id)',
            'Student ID must be unique.'
        ),
        (
            'unique_enrollment_student',
            'unique(enrollment_student_id)',
            'A student can only be linked to one enrollment student.'
        ),
    ]

    _user_account_unique = models.Constraint(
        'UNIQUE(user_id)',
        'A student profile can only be linked to one user account.',
    )

    student_id = fields.Char(
        string='Student ID',
        required=True,
        readonly=True,
        copy=False,
    )

    name = fields.Char(
        string='Full Name',
        required=True,
    )

    first_name = fields.Char(
        string='First Name',
        required=True,
    )

    last_name = fields.Char(
        string='Last Name',
        required=True,
    )

    date_of_birth = fields.Date(
        string='Date of Birth',
    )

    gender = fields.Selection(
        [
            ('male', 'Male'),
            ('female', 'Female'),
            ('other', 'Other'),
        ],
        string='Gender',
    )

    phone = fields.Char(
        string='Phone',
    )

    email = fields.Char(
        string='Email',
    )

    user_id = fields.Many2one(
        'res.users', string='User Account', readonly=True, copy=False,
        ondelete='set null', index=True,
    )

    address = fields.Text(
        string='Address',
    )

    enrollment_student_id = fields.Integer(
        string='Enrollment Student Record ID',
        readonly=True,
        copy=False,
        index=True,
    )

    class_id = fields.Many2one(
        'school.classroom',
        string='Class',
        ondelete='set null',
    )

    teacher_id = fields.Many2one(
        'school.teacher',
        string='Teacher',
        ondelete='set null',
    )

    subject_ids = fields.One2many(
        'school.student.subject',
        'student_id',
        string='Subjects',
    )

    score_ids = fields.One2many(
        'school.student.score',
        'student_id',
        string='Scores',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    status = fields.Selection(
        [
            ('active', 'Active'),
            ('on_hold', 'On Hold'),
            ('graduated', 'Graduated'),
            ('withdrawn', 'Withdrawn'),
        ],
        string='Status',
        default='active',
        required=True,
    )

    notes = fields.Text(
        string='Notes',
    )

    score_line_ids = fields.One2many(
        'school.student.score.line',
        compute='_compute_score_line_ids',
        string='Scores',
    )

    attendance_ids = fields.One2many(
        'school.attendance',
        'student_id',
        string='Attendance History',
        readonly=True,
    )

    # Read-only metrics shown on the student portal profile header.
    profile_subject_count = fields.Integer(
        string='Active Subjects', compute='_compute_profile_metrics',
    )
    profile_attendance_rate = fields.Float(
        string='Attendance Rate', compute='_compute_profile_metrics', digits=(5, 1),
        help='Present and late attendance divided by non-excused attendance records.',
    )
    profile_average_score = fields.Float(
        string='Average Score', compute='_compute_profile_metrics', digits=(5, 2),
        help='Average of finalized subject scores.',
    )
    profile_gpa = fields.Float(
        string='Cumulative GPA', compute='_compute_profile_metrics', digits=(4, 2),
        help='Average GPA points (0.00 to 4.00) from finalized effective subject attempts.',
    )

    makeup_count = fields.Integer(
        string='Makeup Subjects',
        compute='_compute_makeup_count',
    )
    @api.depends('subject_ids', 'subject_ids.is_makeup', 'subject_ids.active')
    def _compute_makeup_count(self):
        for student in self:
            student.makeup_count = len(
                student.subject_ids.filtered(
                    lambda subject: subject.is_makeup and subject.active
                )
            )
    def action_view_makeup_subjects(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Makeup Subjects'),
            'res_model': 'school.student.subject',
            'view_mode': 'list',
            'domain': [
                ('student_id', '=', self.id),
                ('is_makeup', '=', True),
                ('active', '=', True)
            ],
        }

    @api.depends(
        'subject_ids', 'subject_ids.active',
        'attendance_ids', 'attendance_ids.status', 'attendance_ids.date',
        'score_line_ids', 'score_line_ids.score', 'score_line_ids.is_graded',
        'score_line_ids.grade_points',
    )

    def _compute_profile_metrics(self):
        for student in self:
            student.profile_subject_count = len(
                student.subject_ids.filtered(lambda subject: subject.active)
            )
            today = fields.Date.context_today(student)
            attendance = student.attendance_ids.filtered(
                lambda record: record.date and record.date <= today
            )
            countable_attendance = attendance.filtered(
                lambda record: record.status in ('present', 'absent', 'late')
            )
            attended = countable_attendance.filtered(
                lambda record: record.status in ('present', 'late')
            )
            student.profile_attendance_rate = (
                (len(attended) / len(countable_attendance))
                if countable_attendance else 0.0
            )
            finalized_scores = student.score_line_ids.filtered(lambda line: line.is_graded)
            student.profile_average_score = (
                sum(finalized_scores.mapped('score')) / len(finalized_scores)
                if finalized_scores else 0.0
            )
            # Match the transcript GPA calculation: only finalized, effective
            # attempts contribute. A finalized make-up result replaces the
            # corresponding regular attempt through score_line_ids.
            gpa_lines = finalized_scores.filtered(
                lambda line: line.score is not False and line.score is not None
            )
            student.profile_gpa = (
                sum(gpa_lines.mapped('grade_points')) / len(gpa_lines)
                if gpa_lines else 0.0
            )

    @api.constrains('email')
    def _check_unique_school_email(self):
        for student in self:
            if student.email:
                ensure_unique_school_email(
                    self.env,
                    student.email,
                    student_id=student.id,
                    enrollment_student_id=student.enrollment_student_id,
                    user_id=student.user_id.id,
                )

    def action_create_user(self):
        """Create an internal student login, linked to this student profile."""
        self.ensure_one()
        if not (self.env.user.has_group('base.group_system') or self.env.user.has_group('school_system.group_school_admin')):
            raise AccessError(_('Only an administrator can create student accounts.'))
        if self.user_id:
            raise UserError(_('This student already has a user account.'))

        email = normalize_school_email(self.email)
        if not email or '@' not in email or any(character.isspace() for character in email):
            raise UserError(_('Enter a valid student email address before creating an account.'))
        ensure_unique_school_email(
            self.env, email, student_id=self.id,
            enrollment_student_id=self.enrollment_student_id,
        )

        role = self.env.ref('school_system.group_school_student')
        temporary_password = secrets.token_urlsafe(24)
        user = self.env['res.users'].sudo().with_context(no_reset_password=True).create({
            'name': self.name,
            'login': email,
            'email': email,
            'password': temporary_password,
            'company_id': self.env.company.id,
            'company_ids': [Command.set([self.env.company.id])],
            'tz': self.env.user.tz or 'Asia/Phnom_Penh',
        })
        # Odoo 19 manages membership from res.groups.user_ids.
        role.sudo().write({'user_ids': [Command.link(user.id)]})
        self.sudo().write({'user_id': user.id})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Student account created'),
                'message': _('Login: %(login)s | Temporary password: %(password)s. Share it securely and ask the user to change it after their first sign-in.', login=email, password=temporary_password),
                'type': 'success',
                'sticky': True,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    @api.model
    def action_open_my_profile(self):
        """Open the authenticated student's own read-only profile."""
        user = self.env.user
        if not user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only student accounts can open My Profile.'))

        # Resolve the account link independently of student record rules. The
        # returned form is still opened as the real user, and the profile rule
        # continues to enforce user_id == the authenticated user.
        student = self.sudo().with_context(active_test=False).search(
            [('user_id', '=', user.id)], limit=2,
        )
        if not student:
            raise UserError(_(
                'No student profile is linked to this account. Please contact the school administrator.'
            ))
        if len(student) > 1:
            raise AccessError(_('More than one student profile is linked to this account.'))

        # Fail with a clear access check before returning the window action.
        student_as_user = student.with_user(user)
        student_as_user.check_access_rights('read')
        student_as_user.check_access_rule('read')

        profile_view = self.env.ref(
            'school_system.view_school_student_my_profile_form'
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('My Profile'),
            'res_model': 'school.student',
            'res_id': student.id,
            'view_mode': 'form',
            'views': [(profile_view.id, 'form')],
            'target': 'current',
            'context': {
                'form_view_initial_mode': 'readonly',
                'create': False,
                'edit': False,
                'delete': False,
            },
        }

    def action_print_transcript(self):
        self.ensure_one()
        return self.env.ref(
            'school_system.action_report_student_transcript'
        ).report_action(self)

    def action_view_transcript_pdf(self):
        """Open the transcript PDF in the browser without downloading it."""
        self.ensure_one()
        report = self.env.ref('school_system.action_report_student_transcript')
        return {
            'type': 'ir.actions.act_url',
            'url': f'/report/pdf/{report.report_name}/{self.id}',
            'target': 'new',
        }

    @api.depends(
        'score_ids', 'score_ids.subject_score_ids',
        'score_ids.subject_score_ids.score',
        'score_ids.subject_score_ids.is_graded',
        'score_ids.subject_score_ids.subject_id.is_makeup',
        'score_ids.subject_score_ids.subject_id.subject_code',
    )
    def _compute_score_line_ids(self):
        for student in self:
            student.score_line_ids = student.score_ids.mapped(
                'effective_subject_score_ids'
            )

    @api.constrains('class_id', 'teacher_id')
    def _check_teacher_class(self):
        for student in self:
            if (
                student.class_id
                and student.teacher_id
                and student.class_id.teacher_id
                and student.class_id.teacher_id != student.teacher_id
            ):
                raise ValidationError(
                    'The selected teacher does not match the teacher '
                    'assigned to this class.'
                )

    @api.constrains('class_id')
    def _check_class_capacity(self):
        for student in self:
            if not student.class_id:
                continue

            classroom = student.class_id

            student_count = self.search_count([
                ('class_id', '=', classroom.id),
                ('id', '!=', student.id),
            ])

            if student_count >= classroom.capacity:
                raise ValidationError(
                    f'The class "{classroom.name}" has reached its capacity.'
                )

    @api.onchange('class_id')
    def _onchange_class_id(self):
        for student in self:
            if student.class_id and student.class_id.teacher_id:
                student.teacher_id = student.class_id.teacher_id
            else:
                student.teacher_id = False

    def write(self, vals):
        """Keep attendance in the student's current School System class.

        Enrollment records remain unchanged: the student's current class is
        authoritative for regular attendance. Existing attendance dated today
        or later follows the student when their class changes; past attendance
        remains with the classroom where it was originally recorded.
        """
        vals = dict(vals)
        if 'email' in vals:
            vals['email'] = normalize_school_email(vals.get('email')) or False
            if not vals['email'] and any(student.user_id for student in self):
                raise ValidationError(_('A student with a user account must keep a login email.'))
        class_changed = 'class_id' in vals
        previous_class_by_student = {}

        if class_changed:
            previous_class_by_student = {
                student.id: student.class_id.id
                for student in self
            }

            # Mirror the form onchange when class_id is changed through an
            # import, RPC call, or another server-side workflow.
            if 'teacher_id' not in vals:
                new_class = (
                    self.env['school.classroom'].browse(vals['class_id']).exists()
                    if vals.get('class_id') else False
                )
                vals['teacher_id'] = (
                    new_class.teacher_id.id
                    if new_class and new_class.teacher_id
                    else False
                )

        result = super().write(vals)

        if 'email' in vals:
            for student in self:
                if student.user_id:
                    student.user_id.sudo().write({
                        'login': student.email,
                        'email': student.email,
                        'name': student.name,
                    })
                # Applicants remain the authoritative student contact profile.
                # If an administrator edits the mirrored School Student, keep
                # the linked applicant in sync without recursively mirroring it.
                if (
                    student.enrollment_student_id
                    and not self.env.context.get('from_enrollment_system')
                ):
                    applicant = self.env['enroll.student'].sudo().browse(
                        student.enrollment_student_id
                    ).exists()
                    if applicant and applicant.email != student.email:
                        applicant.with_context(from_school_student=True).write({
                            'email': student.email,
                        })

        if class_changed and not self.env.context.get('from_enrollment_system'):
            today = fields.Date.context_today(self)
            Attendance = self.env['school.attendance']
            for student in self:
                old_class_id = previous_class_by_student.get(student.id)
                new_class_id = student.class_id.id
                if not old_class_id or not new_class_id or old_class_id == new_class_id:
                    continue

                # The classroom attendance tabs show today's records. Move
                # today's and any pre-created future rows from the student's
                # former regular classroom. Older records remain historical.
                Attendance.search([
                    ('student_id', '=', student.id),
                    ('class_id', '=', old_class_id),
                    ('date', '>=', today),
                ]).write({'class_id': new_class_id})

        return result

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('from_enrollment_system'):
            raise AccessError(
                'Students must be created through the Enrollment System.'
            )
        for vals in vals_list:
            if 'email' in vals:
                vals['email'] = normalize_school_email(vals.get('email')) or False
        return super().create(vals_list)

    def _create_school_student(self, enrollment=None):
        SchoolStudent = self.env['school.student']

        for student in self:

            values = {
                'student_id': student.student_id,
                'name': student.name,
                'first_name': student.first_name,
                'last_name': student.last_name,
                'date_of_birth': student.date_of_birth,
                'gender': student.gender,
                'phone': student.phone,
                'email': student.email,
                'address': student.address,
                'image_1920': student.image_1920,
                'enrollment_student_id': student.id,
            }

            if enrollment:
                values.update({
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

            school_student = False

            if student.school_student_id:
                school_student = SchoolStudent.browse(
                    student.school_student_id
                )

                if not school_student.exists():
                    student.school_student_id = False
                    school_student = False

            if not school_student:
                school_student = SchoolStudent.with_context(
                    from_enrollment_system=True
                ).create(values)

                student.school_student_id = school_student.id

            else:
                school_student.with_context(
                    from_enrollment_system=True
                ).write(values)

            return school_student


    def _ensure_score_lines_for_subjects(self):
        """Ensure each active student-subject snapshot has a score line."""
        Score = self.env['school.student.score'].sudo()
        ScoreLine = self.env['school.student.score.line'].sudo()
        created_count = 0
        for student in self.sudo():
            score_record = Score.search([('student_id', '=', student.id)], limit=1)
            if not score_record:
                score_record = Score.create({'student_id': student.id})
            for subject in student.subject_ids.filtered('active'):
                existing = ScoreLine.search([
                    ('score_id', '=', score_record.id),
                    ('subject_id', '=', subject.id),
                ], limit=1)
                if not existing:
                    ScoreLine.create({
                        'score_id': score_record.id,
                        'subject_id': subject.id,
                    })
                    created_count += 1
        return created_count
