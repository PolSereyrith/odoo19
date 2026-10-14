from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

class EnrollmentStudyHold(models.Model):
    _name = 'enroll.study.hold'
    _description = 'Student Study Hold'
    _order = 'start_date desc'

    name = fields.Char(
        string='Reference',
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

    start_date = fields.Date(
        string='Hold Start Date',
        required=True,
    )

    end_date = fields.Date(
        string='Expected Return Date',
        required=True,
    )

    duration = fields.Integer(
        string='Duration (Years)',
        compute='_compute_duration',
        store=True,
    )

    reason = fields.Selection(
        [
            ('personal', 'Personal Reasons'),
            ('financial', 'Financial Reasons'),
            ('health', 'Health Reasons'),
            ('work', 'Work'),
            ('family', 'Family Reasons'),
            ('other', 'Other'),
        ],
        string='Reason',
        required=True,
    )

    description = fields.Text(
        string='Details',
    )

    status = fields.Selection(
        [
            ('draft', 'Draft'),
            ('approved', 'Approved'),
            ('active', 'Active'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
    )

    approved_date = fields.Date(
        string='Approval Date',
        readonly=True,
    )

    actual_return_date = fields.Date(
        string='Actual Return Date',
    )

    notes = fields.Text(
        string='Notes',
    )

    @api.depends('start_date', 'end_date')
    def _compute_duration(self):
        for record in self:
            if record.start_date and record.end_date:
                record.duration = (
                    record.end_date.year - record.start_date.year
                )
            else:
                record.duration = 0


    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        for record in self:
            if record.end_date <= record.start_date:
                raise ValidationError(
                    'The expected return date must be after '
                    'the hold start date.'
                )

    @api.constrains('start_date', 'end_date')
    def _check_duration(self):
        for record in self:
            if not record.start_date or not record.end_date:
                continue

            years = record.end_date.year - record.start_date.year

            if years < 1 or years > 2:
                raise ValidationError(
                    'A study hold must be between 1 and 2 years.'
                )

    @api.constrains('student_id', 'status')
    def _check_active_hold(self):
        for record in self:
            if record.status != 'active':
                continue

            active_hold = self.search(
                [
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('status', '=', 'active'),
                ],
                limit=1,
            )

            if active_hold:
                raise ValidationError(
                    'This student already has an active study hold.'
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'enroll.study.hold'
                ) or 'New'

        return super().create(vals_list)

    def action_approve(self):
        for record in self:
            if record.status != 'draft':
                raise UserError(
                    'Only draft study holds can be approved.'
                )

            record.write({
                'status': 'approved',
                'approved_date': fields.Date.context_today(record),
            })

    def action_activate(self):
        for record in self:
            if record.status != 'approved':
                raise UserError(
                    'Only approved study holds can be activated.'
                )

            active_hold = self.search(
                [
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('status', '=', 'active'),
                ],
                limit=1,
            )

            if active_hold:
                raise UserError(
                    'This student already has an active study hold.'
                )

            record.status = 'active'
            record.student_id.status = 'on_hold'


    def action_complete(self):
        for record in self:
            if record.status != 'active':
                raise UserError(
                    'Only active study holds can be completed.'
                )

            record.write({
                'status': 'completed',
                'actual_return_date': fields.Date.context_today(record),
            })

            record.student_id.status = 'enrolled'

    def action_cancel(self):
        for record in self:
            if record.status not in ('draft', 'approved'):
                raise UserError(
                    'Only draft or approved study holds can be cancelled.'
                )

            record.status = 'cancelled'

    def action_reset_to_draft(self):
        for record in self:
            if record.status != 'cancelled':
                raise UserError(
                    'Only cancelled study holds can be reset to draft.'
                )

            record.status = 'draft'