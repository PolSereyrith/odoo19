from odoo import api, fields, models
from odoo.exceptions import ValidationError

class EnrollmentTerm(models.Model):
    _name = 'enroll.term'
    _description = 'Academic Term'
    _order = 'start_date desc'

    name = fields.Char(
        string='Term Name',
        required=True,
    )

    code = fields.Char(
        string='Code',
        required=True,
    )

    academic_year = fields.Integer(
        string='Academic Year',
        required=True,
    )

    year_level = fields.Selection(
        [
            ('1', 'Year 1'),
            ('2', 'Year 2'),
            ('3', 'Year 3'),
            ('4', 'Year 4'),
        ],
        string='Year Level',
        required=True,
    )

    semester = fields.Selection(
        [
            ('1', 'Semester 1'),
            ('2', 'Semester 2'),
        ],
        string='Semester',
        required=True,
    )

    stage_display = fields.Char(
        string='Year / Semester',
        compute='_compute_stage_display',
        store=True,
    )

    @api.depends('year_level', 'semester')
    def _compute_stage_display(self):
        year_labels = dict([('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')])
        semester_labels = dict([('1', 'Semester 1'), ('2', 'Semester 2')])
        for term in self:
            year = year_labels.get(term.year_level, '')
            semester = semester_labels.get(term.semester, '')
            term.stage_display = ' - '.join(part for part in (year, semester) if part)

    start_date = fields.Date(
        string='Start Date',
        required=True,
    )

    end_date = fields.Date(
        string='End Date',
        required=True,
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    description = fields.Text(
        string='Description',
    )

    _sql_constraints = [
        (
            'unique_academic_term',
            'unique(academic_year, year_level, semester)',
            'An academic term already exists for this year and semester.',
        ),
        (
            'unique_term_code',
            'unique(code)',
            'The academic term code must be unique.',
        ),
    ]

    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        for record in self:
            if record.end_date <= record.start_date:
                raise ValidationError(
                    'The end date must be after the start date.'
                )

    @api.model
    def get_current_term(self, year_level=None):
        today = fields.Date.context_today(self)

        domain = [
            ('start_date', '<=', today),
            ('end_date', '>=', today),
            ('active', '=', True),
        ]

        if year_level:
            domain.append(
                ('year_level', '=', year_level)
            )

        return self.search(
            domain,
            order='start_date desc',
            limit=1,
        )