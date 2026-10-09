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
        'school.student.score.line',
        'score_id',
        string='Subjects',
    )

    _unique_student = models.Constraint(
        'UNIQUE(student_id)',
        'A student can only have one score record.',
    )

class SchoolStudentScoreLine(models.Model):
    _name = 'school.student.score.line'
    _description = 'Student Subject Score'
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

    credit = fields.Float(
        string='Credits',
        related='subject_id.credit',
        readonly=True,
    )

    term_name = fields.Char(
        string='Academic Term',
        related='subject_id.term_name',
        readonly=True,
    )

    is_graded = fields.Boolean(
        string='Finalized',
        default=False,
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

    @api.depends('score')
    def _compute_grade(self):
        for record in self:
            if record.score >= 90:
                record.grade = 'A'
            elif record.score >= 80:
                record.grade = 'B'
            elif record.score >= 70:
                record.grade = 'C'
            elif record.score >= 60:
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