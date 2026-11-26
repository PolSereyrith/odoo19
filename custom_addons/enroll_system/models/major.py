from odoo import api, fields, models
from odoo.exceptions import ValidationError


class EnrollmentMajor(models.Model):
    _name = 'enroll.major'
    _description = 'Academic Major'
    _rec_name = 'name'
    _order = 'name, code'

    name = fields.Char(string='Major Name', required=True, index=True)
    code = fields.Char(string='Major Code', required=True, copy=False, default='New', index=True)
    description = fields.Html(string='Programme Description')
    duration_years = fields.Integer(string='Duration (Years)', default=4)
    price = fields.Monetary(string='Major Tuition Fee', currency_field='currency_id', default=0.0)
    text_books_available = fields.Boolean(string='Text Books Available', default=False)
    book_ids = fields.One2many(
        'enroll.major.book', 'major_id', string='Books',
        help='Books offered for this Major, with their prices and applicable academic year.',
    )
    book_table_hidden = fields.Boolean(
        string='Book List Hidden', default=False, copy=False,
        help='Controls whether the editable book catalogue is collapsed on this Major form.',
    )
    text_books_price = fields.Monetary(
        string='Text Books Price', currency_field='currency_id', default=0.0,
        help='Configured optional text books charge for this Major.',
    )
    dormitory_available = fields.Boolean(string='Dormitory Available', default=False)
    dormitory_price = fields.Monetary(
        string='Dormitory Price', currency_field='currency_id', default=0.0,
        help='Configured optional dormitory charge for this Major.',
    )
    currency_id = fields.Many2one(
        'res.currency', string='Currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    subject_ids = fields.One2many('enroll.subject', 'major_id', string='Subjects')
    # Separate One2many fields give each curriculum tab its own widget state.
    # Reusing subject_ids four times in one form caused Odoo's client to reuse
    # the same relational widget/cache across tabs, so every tab showed the same rows.
    year_1_subject_ids = fields.One2many(
        'enroll.subject', 'major_id', string='Year 1 Subjects',
        domain=[('year_level', '=', '1')],
    )
    year_2_subject_ids = fields.One2many(
        'enroll.subject', 'major_id', string='Year 2 Subjects',
        domain=[('year_level', '=', '2')],
    )
    year_3_subject_ids = fields.One2many(
        'enroll.subject', 'major_id', string='Year 3 Subjects',
        domain=[('year_level', '=', '3')],
    )
    year_4_subject_ids = fields.One2many(
        'enroll.subject', 'major_id', string='Year 4 Subjects',
        domain=[('year_level', '=', '4')],
    )
    subject_count = fields.Integer(string='Subjects', compute='_compute_subject_summary')
    year_levels_display = fields.Char(string='Academic Years', compute='_compute_subject_summary')
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('major_code_unique', 'unique(code)', 'Major codes must be unique.'),
        ('major_name_unique', 'unique(name)', 'Major names must be unique.'),
    ]

    @api.depends('subject_ids', 'subject_ids.year_level')
    def _compute_subject_summary(self):
        labels = dict([('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')])
        for major in self:
            levels = sorted(set(major.subject_ids.mapped('year_level')))
            major.subject_count = len(major.subject_ids)
            major.year_levels_display = ', '.join(labels.get(level, level) for level in levels)

    def action_hide_book_table(self):
        """Collapse the editable book catalogue on the Major form."""
        self.ensure_one()
        self.write({'book_table_hidden': True})
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_show_book_table(self):
        """Expand the editable book catalogue on the Major form."""
        self.ensure_one()
        self.write({'book_table_hidden': False})
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_open_subjects(self):
        """Open this Major's subject catalogue for detailed editing and bulk import."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': '%s Subjects' % self.name,
            'res_model': 'enroll.subject',
            'view_mode': 'list,form',
            'domain': [('major_id', '=', self.id)],
            'context': {
                'default_major_id': self.id,
                # The catalogue can add subjects outside the Year 1–4 tabs.
                # Provide a safe initial year so required year_level is never blank;
                # users can still choose another year on the subject form.
                'default_year_level': '1',
                'search_default_group_year': 0,
            },
        }

    @api.model
    def _apply_curriculum_year_to_commands(self, vals):
        """Stamp the year onto inline subject-create commands from each year tab.

        Odoo's editable One2many list can submit its create commands through the
        parent Major write rather than preserving the field's context on the
        child create call. In that path a model default of Year 1 can otherwise
        win. The One2many field name is unambiguous, so normalize commands here
        before the ORM creates any subject rows.
        """
        vals = dict(vals)
        year_fields = {
            'year_1_subject_ids': '1',
            'year_2_subject_ids': '2',
            'year_3_subject_ids': '3',
            'year_4_subject_ids': '4',
        }
        for field_name, year_level in year_fields.items():
            commands = vals.get(field_name)
            if not commands:
                continue
            normalized = []
            for command in commands:
                # x2many command 0 is (0, 0, values): create a new subject.
                # Only stamp creates; links and edits to existing subjects are
                # deliberately left unchanged.
                if isinstance(command, (tuple, list)) and len(command) >= 3 and command[0] == 0:
                    command = list(command)
                    subject_vals = dict(command[2] or {})
                    subject_vals['year_level'] = year_level
                    command[2] = subject_vals
                    command = tuple(command)
                normalized.append(command)
            vals[field_name] = normalized
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._apply_curriculum_year_to_commands(vals) for vals in vals_list]
        for vals in vals_list:
            if not vals.get('code') or vals.get('code') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('enroll.major') or 'MAJ'
        return super().create(vals_list)

    def write(self, vals):
        vals = self._apply_curriculum_year_to_commands(vals)
        return super().write(vals)

    @api.constrains('price', 'text_books_price', 'dormitory_price', 'duration_years')
    def _check_major_values(self):
        for major in self:
            if any(amount < 0 for amount in (major.price, major.text_books_price, major.dormitory_price)):
                raise ValidationError('Major, text books, and dormitory fees cannot be negative.')
            if major.duration_years < 1 or major.duration_years > 4:
                raise ValidationError('Major duration must be between 1 and 4 years in the current academic structure.')
            subjects_beyond_duration = major.subject_ids.filtered(
                lambda subject: int(subject.year_level or '0') > major.duration_years
            )
            books_beyond_duration = major.book_ids.filtered(
                lambda book: int(book.year_level or '0') > major.duration_years
            )
            if subjects_beyond_duration:
                raise ValidationError(
                    'A Major cannot contain subjects assigned to a year beyond its duration: %s.'
                    % ', '.join(subjects_beyond_duration.mapped('name'))
                )
            if books_beyond_duration:
                raise ValidationError(
                    'A Major cannot contain books assigned to a year beyond its duration: %s.'
                    % ', '.join(books_beyond_duration.mapped('name'))
                )


class EnrollmentMajorBook(models.Model):
    _name = 'enroll.major.book'
    _inherit = ['image.mixin']
    _description = 'Major Text Book'
    _order = 'year_level, sequence, name'

    sequence = fields.Integer(default=10)
    major_id = fields.Many2one(
        'enroll.major', string='Major', required=True,
        ondelete='cascade', index=True,
    )
    name = fields.Char(string='Book', required=True)
    price = fields.Monetary(
        string='Price', currency_field='currency_id', required=True, default=0.0,
    )
    currency_id = fields.Many2one(
        'res.currency', related='major_id.currency_id',
        string='Currency', readonly=True, store=True,
    )
    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Available Year', required=True, default='1',
    )

    @api.constrains('price', 'year_level', 'major_id')
    def _check_book_details(self):
        for book in self:
            if book.price < 0:
                raise ValidationError('Book prices cannot be negative.')
            if book.major_id and int(book.year_level or '0') > book.major_id.duration_years:
                raise ValidationError(
                    "The available year for \"%s\" cannot exceed this Major's duration (%s years)."
                    % (book.name, book.major_id.duration_years)
                )


class EnrollmentSubject(models.Model):
    _inherit = 'enroll.subject'

    major_id = fields.Many2one(
        'enroll.major', string='Major', ondelete='restrict', index=True,
        domain="[('active', '=', True)]",
    )

    @api.constrains('major_id', 'active', 'year_level')
    def _check_major_required(self):
        for subject in self:
            if subject.active and not subject.major_id:
                raise ValidationError('Assign every active subject to a major.')
            if subject.major_id and int(subject.year_level or '0') > subject.major_id.duration_years:
                raise ValidationError(
                    'The subject year cannot exceed the duration of its Major (%s years).'
                    % subject.major_id.duration_years
                )
