from odoo import api, fields, models
from odoo.exceptions import ValidationError

class SchoolStudentScore(models.Model):
    _name = 'school.student.score'
    _description = 'Student Scores'
    _rec_name = 'student_id'
    _order = 'student_id'

    student_id = fields.Many2one(
        'school.student',
        string='Student',
        required=True,
        ondelete='cascade',
        readonly=True,
    )

    student_id_number = fields.Char(
        string='Student ID',
        related='student_id.student_id',
        readonly=True,
    )

    subject_score_ids = fields.One2many(
        'school.student.score.line', 'score_id', string='All Subject Attempts',
    )

    effective_subject_score_ids = fields.Many2many(
        'school.student.score.line', compute='_compute_effective_subject_score_ids',
        string='Effective Subject Scores',
    )

    @api.depends(
        'subject_score_ids',
        'subject_score_ids.score',
        'subject_score_ids.is_graded',
        'subject_score_ids.subject_id.is_makeup',
        'subject_score_ids.subject_id.subject_code',
        'subject_score_ids.subject_id.subject_name',
        'subject_score_ids.subject_id.term_name',
        # enroll_subject_id is defined by the base snapshot model. Major is
        # an optional related field added later by enroll_system, so it must
        # not be a dependency of this base School System compute.
        'subject_score_ids.subject_id.enroll_subject_id',
    )
    def _compute_effective_subject_score_ids(self):
        for record in self:
            lines = record.subject_score_ids
            makeup_by_code = {}
            def subject_key(line):
                snapshot = line.subject_id
                source = snapshot.enroll_subject_id if snapshot else False
                # This integer reference exists in the base School System and
                # becomes a Many2one in Enrollment System; handle both forms.
                source_id = source.id if hasattr(source, 'id') else source
                major_id = (
                    line.major_id.id
                    if 'major_id' in line._fields and line.major_id
                    else 0
                )
                # Subject codes are not guaranteed to be unique in legacy data.
                # A make-up attempt for one subject must not hide another subject
                # that happens to reuse the same code.
                fallback_code = line.subject_code or ''
                fallback_name = line.subject_name or ''
                fallback_term = line.term_name or ''
                return (
                    ('source', source_id)
                    if source_id
                    else ('legacy', major_id, fallback_code, fallback_name, fallback_term,
                          line.id if not (fallback_code or fallback_name) else 0)
                )

            for line in lines.filtered(lambda item: item.subject_id.is_makeup):
                key = subject_key(line)
                previous = makeup_by_code.get(key)
                if not previous or line.id > previous.id:
                    makeup_by_code[key] = line
            hidden_codes = set(makeup_by_code)
            effective = lines.filtered(lambda item: not item.subject_id.is_makeup and subject_key(item) not in hidden_codes)
            effective |= lines.filtered(lambda item: item.subject_id.is_makeup and makeup_by_code.get(subject_key(item)) == item)
            record.effective_subject_score_ids = effective

    _unique_student = models.Constraint(
        'UNIQUE(student_id)',
        'A student can only have one score record.',
    )

class SchoolStudentScoreLine(models.Model):
    _name = 'school.student.score.line'
    _description = 'Student Subject Score'
    _rec_name = 'name'
    _order = 'term_name, subject_code'

    score_id = fields.Many2one(
        'school.student.score',
        string='Score Record',
        required=True,
        ondelete='cascade',
    )

    subject_id = fields.Many2one(
        'school.student.subject',
        string='Subject',
        required=True,
        ondelete='restrict',
    )

    name = fields.Char(
        string='Score Entry',
        compute='_compute_name',
        store=True,
    )

    @api.depends('subject_id.subject_code', 'subject_id.subject_name', 'subject_id.term_name', 'score')
    def _compute_name(self):
        for record in self:
            code = record.subject_id.subject_code or ''
            subject = record.subject_id.subject_name or 'Subject'
            term = record.subject_id.term_name or 'Unspecified term'
            score = record.score or 0.0
            record.name = '%s - %s (%s) - %.2f%%' % (code, subject, term, score)

    subject_code = fields.Char(
        string='Subject Code',
        related='subject_id.subject_code',
        readonly=True,
    )

    subject_name = fields.Char(
        string='Subject Name',
        related='subject_id.subject_name',
        readonly=True,
    )

    student_id = fields.Many2one(
        'school.student',
        string='Student',
        related='score_id.student_id',
        store=True,
        readonly=True,
        index=True,
    )

    student_id_number = fields.Char(
        string='Student ID',
        related='score_id.student_id_number',
        store=True,
        readonly=True,
        index=True,
    )

    is_makeup = fields.Boolean(
        string='Makeup Subject',
        related='subject_id.is_makeup',
        readonly=True,
        index=True,
    )

    attempt_type = fields.Selection(
        [
            ('regular', 'Regular'),
            ('makeup', 'Makeup'),
        ],
        string='Attempt Type',
        compute='_compute_attempt_type',
        store=True,
        index=True,
    )

    @api.depends('subject_id.is_makeup')
    def _compute_attempt_type(self):
        for record in self:
            record.attempt_type = 'makeup' if record.is_makeup else 'regular'

    term_name = fields.Char(
        string='Academic Term',
        related='subject_id.term_name',
        store=True,
        index=True,
        readonly=True,
    )

    is_graded = fields.Boolean(
        string='Finalized',
        default=False,
    )

    is_failed = fields.Boolean(
        string='Failed',
        compute='_compute_is_failed',
        store=True,
    )

    score = fields.Float(
        string='Score',
        digits=(16, 2),
    )

    grade = fields.Selection(
        [
            ('A', 'A'),
            ('B', 'B'),
            ('C', 'C'),
            ('D', 'D'),
            ('F', 'F'),
        ],
        string='Grade',
        compute='_compute_grade',
        store=True,
    )

    remarks = fields.Text(
        string='Remarks',
    )

    _unique_score_subject = models.Constraint(
        'UNIQUE(score_id, subject_id)',
        'A subject can only appear once in a student score record.',
    )

    @api.depends('score', 'is_graded')
    def _compute_is_failed(self):
        for record in self:
            record.is_failed = bool(record.is_graded and record.score is not False and record.score is not None and record.score < 50)

    @api.depends('score')
    def _compute_grade(self):
        for record in self:
            score = record.score if record.score is not False and record.score is not None else -1
            if score >= 90:
                record.grade = 'A'
            elif score >= 80:
                record.grade = 'B'
            elif score >= 70:
                record.grade = 'C'
            elif score >= 50:
                record.grade = 'D'
            else:
                record.grade = 'F'

    @api.constrains('score')
    def _check_score(self):
        for record in self:
            if record.score < 0 or record.score > 100:
                raise ValidationError(
                    'The score must be between 0 and 100.'
                )