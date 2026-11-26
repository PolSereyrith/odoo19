from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


GRADE_POINT_BY_LETTER = {
    'A': 4.0,
    'B': 3.0,
    'C': 2.0,
    'D': 1.0,
    'F': 0.0,
}


def _score_subject_attempt_key(line):
    """Return a stable key shared by regular and makeup subject attempts."""
    snapshot = line.subject_id
    source = snapshot.enroll_subject_id if snapshot else False
    source_id = source.id if hasattr(source, 'id') else source
    major_id = (
        line.major_id.id
        if 'major_id' in line._fields and line.major_id
        else 0
    )
    code = line.subject_code or ''
    name = line.subject_name or ''
    term = line.term_name or ''
    if source_id:
        return ('source', source_id)
    return ('legacy', major_id, code, name, term, line.id if not (code or name) else 0)


def select_effective_subject_attempts(lines):
    """Keep regular scores until a finalized makeup score replaces them.

    Only the latest finalized makeup attempt (by record id) replaces the
    corresponding regular attempt. Draft/ungraded makeup rows never hide a
    valid original score.
    """
    makeup_by_subject = {}
    for line in lines.filtered(lambda item: item.is_makeup and item.is_graded):
        key = _score_subject_attempt_key(line)
        previous = makeup_by_subject.get(key)
        if not previous or line.id > previous.id:
            makeup_by_subject[key] = line

    selected = lines.filtered(
        lambda item: not item.is_makeup
        and _score_subject_attempt_key(item) not in makeup_by_subject
    )
    selected |= lines.filtered(
        lambda item: item.is_makeup
        and item.is_graded
        and makeup_by_subject.get(_score_subject_attempt_key(item)) == item
    )
    return selected

class SchoolScoreAttemptType(models.Model):
    _name = 'school.score.attempt.type'
    _description = 'Score Subject Type'
    _rec_name = 'name'
    _order = 'sequence, id'

    name = fields.Char(string='Name', required=True, translate=True)
    code = fields.Selection(
        [('regular', 'Regular Subjects'), ('makeup', 'Make-up Subjects')],
        string='Code',
        required=True,
    )
    sequence = fields.Integer(string='Sequence', default=10, required=True)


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
        # enroll_subject_id is an integer in the base module and becomes a
        # Many2one in enroll_system. Do not depend on optional bridge fields.
        'subject_score_ids.subject_id.enroll_subject_id',
    )
    def _compute_effective_subject_score_ids(self):
        for record in self:
            record.effective_subject_score_ids = select_effective_subject_attempts(
                record.subject_score_ids
            )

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
            ('regular', 'Regular Subjects'),
            ('makeup', 'Make-up Subjects'),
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

    attempt_type_filter_id = fields.Many2one(
        'school.score.attempt.type',
        string='Subject Type',
        compute='_compute_attempt_type_filter_id',
        store=True,
        index=True,
        search='_search_attempt_type_filter_id',
        help='Stored classification used by the Scores search panel.',
    )

    @api.depends('attempt_type')
    def _compute_attempt_type_filter_id(self):
        # This helper maps the existing selection to sequence-ordered lookup
        # records so the Search Panel can display Regular before Make-up.
        attempt_types = self.env['school.score.attempt.type'].sudo().search([])
        by_code = {record.code: record for record in attempt_types}
        for record in self:
            record.attempt_type_filter_id = by_code.get(record.attempt_type)

    @api.model
    def _search_attempt_type_filter_id(self, operator, value):
        attempt_type_model = self.env['school.score.attempt.type'].sudo()

        # Odoo 19 SearchPanel can pass an OrderedSet for ``in`` / ``not in``.
        # PostgreSQL cannot adapt that container directly, so normalize all
        # incoming identifiers to a plain Python list before browse().
        def normalize_ids(raw_value):
            if not raw_value:
                return []
            if hasattr(raw_value, 'ids'):
                raw_ids = raw_value.ids
            elif isinstance(raw_value, (list, tuple, set)) or (
                not isinstance(raw_value, (str, bytes)) and hasattr(raw_value, '__iter__')
            ):
                raw_ids = list(raw_value)
            else:
                raw_ids = [raw_value]
            return [int(record_id) for record_id in raw_ids if record_id]

        if operator in ('=', '==', '=?'):
            if operator == '=?' and not value:
                return []
            ids = normalize_ids(value)
            selected = attempt_type_model.browse(ids).exists() if ids else attempt_type_model
            return [('attempt_type', '=', selected.code)] if selected else [('id', '=', 0)]
        if operator in ('!=', '<>'):
            ids = normalize_ids(value)
            selected = attempt_type_model.browse(ids).exists() if ids else attempt_type_model
            return [('attempt_type', '!=', selected.code)] if selected else [('attempt_type', '!=', False)]
        if operator in ('in', 'not in'):
            ids = normalize_ids(value)
            codes = attempt_type_model.browse(ids).exists().mapped('code') if ids else []
            return [('attempt_type', operator, codes)]
        return NotImplemented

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

    grade_points = fields.Float(
        string='Grade Points',
        compute='_compute_grade_points',
        store=True,
        digits=(4, 2),
        help='GPA points derived from the configured letter-grade bands: A=4, B=3, C=2, D=1, F=0.',
    )

    @api.depends('grade')
    def _compute_grade_points(self):
        for record in self:
            record.grade_points = GRADE_POINT_BY_LETTER.get(record.grade, 0.0)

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

    def write(self, vals):
        # Teachers may grade only the actual score fields. They cannot move a
        # line to another student/subject or alter its identity through RPC.
        if (
            self.env.user.has_group('school_system.group_school_teacher')
            and not (self.env.user.has_group('base.group_system') or self.env.user.has_group('school_system.group_school_admin'))
        ):
            allowed_fields = {'score', 'is_graded', 'remarks'}
            forbidden_fields = set(vals) - allowed_fields
            if forbidden_fields:
                raise AccessError(
                    'Teachers may update only Score, Finalized, and Remarks on their assigned subjects.'
                )
        return super().write(vals)

    @api.constrains('score')
    def _check_score(self):
        for record in self:
            if record.score < 0 or record.score > 100:
                raise ValidationError(
                    'The score must be between 0 and 100.'
                )