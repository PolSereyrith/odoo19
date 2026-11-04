from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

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
