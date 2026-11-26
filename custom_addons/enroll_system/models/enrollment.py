from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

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

    major_id = fields.Many2one(
        'enroll.major', string='Major', ondelete='restrict', index=True,
        domain="[('active', '=', True)]",
    )
    currency_id = fields.Many2one(
        'res.currency', string='Currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    major_price = fields.Monetary(
        string='Major Fee', currency_field='currency_id', default=0.0,
        help='Fee snapshot captured when this enrollment is created. Make-up enrollment costs 25% of the Major fee per selected failed subject.',
    )
    # Keep the original technical field names to preserve existing enrollment data.
    # Legacy fields remain for existing enrollment receipts and integrations.
    # New enrollments select individual books from the Major's book catalogue.
    books_required = fields.Boolean(string='Text Books Required', default=False, copy=False)
    books_cost = fields.Monetary(string='Text Books Cost', currency_field='currency_id', default=0.0, copy=False)
    book_line_ids = fields.One2many(
        'enroll.enrollment.book.line', 'enrollment_id',
        string='Books Purchased', copy=False,
    )
    major_text_books_available = fields.Boolean(related='major_id.text_books_available', readonly=True)
    dormitory_required = fields.Boolean(string='Dormitory Required', default=False)
    dormitory_cost = fields.Monetary(string='Dormitory Cost', currency_field='currency_id', default=0.0)
    major_dormitory_available = fields.Boolean(related='major_id.dormitory_available', readonly=True)
    other_cost = fields.Monetary(string='Other Charges', currency_field='currency_id', default=0.0)
    payment_method = fields.Selection(
        selection=[('cash', 'Cash'), ('bank', 'Bank')],
        string='Payment method',
        copy=False,
        help="The payment method will be used for enrollment receipt.",
    )
    payment_confirmed = fields.Boolean(
        string='Payment Received', default=False, copy=False, readonly=True,
        help='Confirmed by an authorized school administrator after the payment is received. If a tuition invoice is linked, its Accounting payment status is used instead.',
    )
    payment_confirmed_at = fields.Datetime(
        string='Payment Confirmed On', readonly=True, copy=False,
    )
    payment_confirmed_by = fields.Many2one(
        'res.users', string='Payment Confirmed By', readonly=True, copy=False,
    )
    enroll_duration = fields.Selection(
        selection=[('one_semester', 'One Semester'), ('full_year', 'One Year')],
        string='Enrollment Duration',
        copy=False,
        help="One Year doubles the regular Major fee and covers both semesters of the same academic year and year level. Make-up enrollment pricing remains based on the failed-subject rule."
    )
    total_amount = fields.Monetary(
        string='Receipt Total', currency_field='currency_id',
        compute='_compute_total_amount', store=True,
    )

    is_latest_for_student = fields.Boolean(
        string='Latest Enrollment for Student',
        default=False,
        readonly=True,
        copy=False,
        index=True,
        help=(
            'Marks the newest regular enrollment and newest make-up enrollment '
            'for this student. Older records are retained as history.'
        ),
    )

    is_makeup = fields.Boolean(
        string='Makeup',
        default=False,
        copy=False,
    )

    enrollment_type = fields.Selection(
        [('regular', 'Regular Enrollment'), ('makeup', 'Make-up Enrollment')],
        string='Enrollment Type',
        compute='_compute_enrollment_type',
        store=True,
        index=True,
    )

    makeup_candidate_line_ids = fields.Many2many(
        'school.student.score.line',
        string='Available Failed Subjects',
        compute='_compute_makeup_candidates',
    )
    makeup_major_ids = fields.Many2many(
        'enroll.major',
        string='Majors with Failed Subjects',
        compute='_compute_makeup_candidates',
    )

    failed_subject_line_ids = fields.Many2many(
        'school.student.score.line',
        'enroll_enrollment_makeup_failed_rel',
        'enrollment_id',
        'score_line_id',
        string='Failed Subjects to Retake',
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

    @api.depends('is_makeup')
    def _compute_enrollment_type(self):
        for record in self:
            record.enrollment_type = 'makeup' if record.is_makeup else 'regular'

    @api.depends('student_id', 'school_student_id')
    def _compute_makeup_candidates(self):
        for record in self:
            failed_lines = self.env['school.student.score.line']
            if record.student_id and record.school_student_id:
                failed_lines = record.school_student_id._get_unresolved_failed_lines()
            record.makeup_candidate_line_ids = failed_lines
            record.makeup_major_ids = failed_lines.mapped('major_id').filtered(lambda major: major)

    def init(self):
        # Backfill the new relation for enrollments created before multi-select.
        self.env.cr.execute("SELECT to_regclass('enroll_enrollment_makeup_failed_rel')")
        relation_exists = self.env.cr.fetchone()[0]
        if relation_exists:
            self.env.cr.execute("""
                INSERT INTO enroll_enrollment_makeup_failed_rel (enrollment_id, score_line_id)
                SELECT id, failed_subject_line_id
                  FROM enroll_enrollment
                 WHERE failed_subject_line_id IS NOT NULL
                ON CONFLICT DO NOTHING
            """)

        # Backfill latest regular and latest make-up records for every student.
        self.env.cr.execute("""
            WITH ranked AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY student_id, is_makeup
                           ORDER BY enrollment_date DESC NULLS LAST, id DESC
                       ) AS row_number
                  FROM enroll_enrollment
            )
            UPDATE enroll_enrollment AS enrollment
               SET is_latest_for_student = (ranked.row_number = 1)
              FROM ranked
             WHERE enrollment.id = ranked.id
               AND enrollment.is_latest_for_student IS DISTINCT FROM (ranked.row_number = 1)
        """)

    @api.model
    def _many2many_command_ids(self, commands):
        '''Extract the resulting IDs from common ORM Many2many commands.'''
        if not commands:
            return []
        if isinstance(commands, int):
            return [commands]
        ids = []
        for command in commands:
            if not isinstance(command, (tuple, list)) or not command:
                continue
            operation = command[0]
            if operation == 6:
                ids = list(command[2] or [])
            elif operation == 5:
                ids = []
            elif operation == 4 and command[1] not in ids:
                ids.append(command[1])
            elif operation in (2, 3) and command[1] in ids:
                ids.remove(command[1])
        return ids

    def _get_makeup_failed_lines(self):
        self.ensure_one()
        # Prefer the multi-select relation. Fall back to the legacy field for
        # records or API calls that have not yet populated the new relation.
        lines = self.failed_subject_line_ids
        if not lines and self.failed_subject_line_id:
            lines = self.failed_subject_line_id
        return lines.sorted('id')

    def _get_makeup_subject_for_line(self, failed_line):
        self.ensure_one()
        if not failed_line:
            return self.env['enroll.subject']
        snapshot = failed_line.subject_id
        subject = snapshot.enroll_subject_id if snapshot else False
        if not subject and snapshot and snapshot.subject_code:
            domain = [('code', '=', snapshot.subject_code), ('active', '=', True)]
            if failed_line.major_id:
                domain.append(('major_id', '=', failed_line.major_id.id))
            subject = self.env['enroll.subject'].search(domain, limit=1)
        return subject or self.env['enroll.subject']

    def _get_makeup_subjects(self):
        self.ensure_one()
        subjects = self.env['enroll.subject']
        for failed_line in self._get_makeup_failed_lines():
            subjects |= self._get_makeup_subject_for_line(failed_line)
        return subjects.filtered(lambda subject: subject and subject.active)

    @api.model
    def _calculate_makeup_major_price(self, major, failed_lines):
        """Charge 25% of the Major price for each distinct failed subject."""
        if not major:
            return 0.0
        subject_keys = set()
        for failed_line in failed_lines:
            snapshot = failed_line.subject_id
            subject = snapshot.enroll_subject_id if snapshot else False
            if subject:
                key = ('subject', subject.id)
            else:
                major_id = failed_line.major_id.id if failed_line.major_id else major.id
                key = (
                    'legacy', major_id, failed_line.subject_code or '',
                    failed_line.subject_name or '',
                    failed_line.id if not (failed_line.subject_code or failed_line.subject_name) else 0,
                )
            subject_keys.add(key)
        subject_count = len(subject_keys)
        amount = (major.price or 0.0) * 0.25 * subject_count
        currency = major.currency_id
        return currency.round(amount) if currency else amount

    def _get_current_major_fee_amount(self):
        """Return the duration-adjusted regular fee or make-up subject fee."""
        self.ensure_one()
        if not self.major_id:
            return 0.0
        if self.is_makeup:
            # Make-up enrollments retain the dedicated 25%-per-failed-subject rule.
            return self._calculate_makeup_major_price(
                self.major_id, self._get_makeup_failed_lines()
            )

        amount = self.major_id.price or 0.0
        if self.enroll_duration == 'full_year':
            amount *= 2
        currency = self.currency_id or self.major_id.currency_id
        return currency.round(amount) if currency else amount

    @api.onchange('enroll_duration')
    def _onchange_enroll_duration(self):
        """Refresh the Major fee as soon as the enrollment duration changes."""
        for record in self:
            if record.major_id:
                record.major_price = record._get_current_major_fee_amount()

    @api.depends(
        'major_price', 'books_required', 'books_cost',
        'book_line_ids', 'book_line_ids.price',
        'dormitory_required', 'dormitory_cost', 'other_cost',
    )
    def _compute_total_amount(self):
        for record in self:
            # Prefer itemized book lines. Existing enrollments without book
            # lines continue using their legacy Text Books fee snapshot.
            books_amount = (
                sum(record.book_line_ids.mapped('price'))
                if record.book_line_ids
                else (record.books_cost if record.books_required else 0.0)
            )
            record.total_amount = (
                (record.major_price or 0.0)
                + books_amount
                + (record.dormitory_cost if record.dormitory_required else 0.0)
                + (record.other_cost or 0.0)
            )

    @api.onchange('major_id')
    def _onchange_major_id(self):
        for record in self:
            record.major_price = record._get_current_major_fee_amount()
            # Fee amounts are copied as enrollment snapshots; changing Major pricing
            # later must not silently rewrite existing receipts.
            record.book_line_ids = [(5, 0, 0)]
            record.books_required = False
            record.books_cost = 0.0
            record.dormitory_required = False
            record.dormitory_cost = (
                record.major_id.dormitory_price
                if record.major_id and record.major_id.dormitory_available else 0.0
            )
            if record.major_id and record.major_id.currency_id:
                record.currency_id = record.major_id.currency_id
            if record.major_id and record.class_id and record.class_id.major_id and record.class_id.major_id != record.major_id:
                record.class_id = False
            if record.is_makeup:
                selected = record._get_makeup_failed_lines()
                if selected.filtered(
                    lambda line: (line.major_id or record._get_makeup_subject_for_line(line).major_id) != record.major_id
                ):
                    record.failed_subject_line_ids = [(5, 0, 0)]
                    record.failed_subject_line_id = False
                    selected = self.env['school.student.score.line']
                record._set_default_makeup_term()
            elif record.student_id:
                eligible = record._get_eligible_regular_terms(record.student_id, record.major_id)
                # Each Major has its own term progression. Re-select its first
                # available term when the Major changes so a second Major can
                # start in the same academic term as the first.
                record.term_id = eligible[:1] or False
            if record.major_id and record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()
            elif not record.major_id and not record.is_makeup:
                record.line_ids = [(5, 0, 0)]
            record.major_price = record._get_current_major_fee_amount()
        if len(self) == 1 and self.student_id and not self.is_makeup:
            eligible = self._get_eligible_regular_terms(self.student_id, self.major_id)
            return {'domain': {'term_id': [('id', 'in', eligible.ids)]}}
        return {}

    @api.onchange('book_line_ids')
    def _onchange_book_line_ids(self):
        for record in self:
            record.books_required = False
            record.books_cost = 0.0

    @api.onchange('term_id')
    def _onchange_term_for_selected_books(self):
        for record in self:
            if not record.term_id or not record.book_line_ids:
                continue
            incompatible_lines = record.book_line_ids.filtered(
                lambda line: line.year_level != record.term_id.year_level
            )
            if incompatible_lines:
                compatible_lines = record.book_line_ids.filtered(
                    lambda line: line.year_level == record.term_id.year_level
                )
                record.book_line_ids = compatible_lines
                record.books_required = False
                record.books_cost = 0.0
                return {
                    'warning': {
                        'title': 'Book availability',
                        'message': 'Books are limited to the academic year shown in their Available Year. Incompatible selections were removed.',
                    }
                }

    @api.constrains('major_id', 'term_id', 'book_line_ids')
    def _check_selected_books(self):
        for record in self:
            if not record.book_line_ids:
                continue
            if not record.major_id:
                raise ValidationError('Select a Major before choosing books.')
            if not record.major_id.text_books_available:
                raise ValidationError('Books cannot be selected because Text Books Available is disabled for this Major.')
            other_major_lines = record.book_line_ids.filtered(
                lambda line: line.book_id.major_id != record.major_id
            )
            if other_major_lines:
                raise ValidationError('You can only select books offered by the selected Major.')
            if record.term_id:
                wrong_year_lines = record.book_line_ids.filtered(
                    lambda line: line.year_level != record.term_id.year_level
                )
                if wrong_year_lines:
                    raise ValidationError('Selected books must be available for the academic year of the enrolling term.')
            duplicate_book_ids = record.book_line_ids.mapped('book_id').ids
            if len(duplicate_book_ids) != len(set(duplicate_book_ids)):
                raise ValidationError('A book can only be added once to the same enrollment.')

    @api.onchange('books_required')
    def _onchange_books_required(self):
        for record in self:
            if not record.books_required:
                record.books_cost = 0.0
            elif record.major_id and record.major_id.text_books_available and not record.books_cost:
                record.books_cost = record.major_id.text_books_price

    @api.onchange('dormitory_required')
    def _onchange_dormitory_required(self):
        for record in self:
            if not record.dormitory_required:
                record.dormitory_cost = 0.0
            elif record.major_id and record.major_id.dormitory_available and not record.dormitory_cost:
                record.dormitory_cost = record.major_id.dormitory_price

    def action_mark_payment_received(self):
        """Record cash/bank receipt after an administrator verifies payment."""
        if not (
            self.env.user.has_group('base.group_system')
            or self.env.user.has_group('school_system.group_school_admin')
        ):
            from odoo.exceptions import AccessError
            raise AccessError('Only a school administrator can confirm enrollment payment.')
        for enrollment in self:
            if enrollment.status not in ('approved', 'enrolled', 'completed'):
                raise UserError('Payment can only be confirmed for an approved or active enrollment.')
            if not enrollment.payment_method:
                raise UserError('Select Cash or Bank as the payment method before confirming payment.')
            enrollment.sudo().write({
                'payment_confirmed': True,
                'payment_confirmed_at': fields.Datetime.now(),
                'payment_confirmed_by': self.env.user.id,
            })
        return True

    def action_reopen_payment_confirmation(self):
        """Allow an administrator to correct an incorrectly confirmed receipt."""
        if not (
            self.env.user.has_group('base.group_system')
            or self.env.user.has_group('school_system.group_school_admin')
        ):
            from odoo.exceptions import AccessError
            raise AccessError('Only a school administrator can change payment confirmation.')
        self.sudo().write({
            'payment_confirmed': False,
            'payment_confirmed_at': False,
            'payment_confirmed_by': False,
        })
        return True

    def action_view_receipt_pdf(self):
        self.ensure_one()
        if not self.major_id:
            raise UserError('Select a major before viewing its receipt.')
        report = self.env.ref('enroll_system.action_report_enrollment_receipt')
        return {
            'type': 'ir.actions.act_url',
            'url': '/report/pdf/%s/%s' % (report.report_name, self.id),
            'target': 'new',
        }

    def action_print_receipt_pdf(self):
        self.ensure_one()
        if not self.major_id:
            raise UserError('Select a major before printing its receipt.')
        return self.env.ref('enroll_system.action_report_enrollment_receipt').report_action(self)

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
                if not record.major_id and len(record.makeup_major_ids) == 1:
                    record.major_id = record.makeup_major_ids[0]
                    record.major_price = record._get_current_major_fee_amount()
                    if record.major_id.currency_id:
                        record.currency_id = record.major_id.currency_id
                record._set_makeup_term_domain()
                if record._get_makeup_failed_lines():
                    record._set_default_makeup_term()
            else:
                term = record._get_next_term_for_student(record.student_id, record.major_id)
                record.term_id = term or False

            if record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()
            else:
                record.line_ids = [(5, 0, 0)]

    @api.onchange('failed_subject_line_ids')
    def _onchange_failed_subject_lines(self):
        warning_message = False
        for record in self:
            lines = record.failed_subject_line_ids
            if not lines:
                record.failed_subject_line_id = False
                record.line_ids = [(5, 0, 0)]
                if record.is_makeup:
                    record.major_price = 0.0
                continue

            first_line = lines[0]
            first_subject = record._get_makeup_subject_for_line(first_line)
            selected_major = first_line.major_id or (first_subject.major_id if first_subject else False)
            selected_year = first_subject.year_level if first_subject else False
            compatible = self.env['school.student.score.line']
            for failed_line in lines:
                subject = record._get_makeup_subject_for_line(failed_line)
                line_major = failed_line.major_id or (subject.major_id if subject else False)
                same_major = line_major == selected_major
                same_year = subject and selected_year and subject.year_level == selected_year
                if same_major and same_year:
                    compatible |= failed_line

            if len(compatible) != len(lines):
                record.failed_subject_line_ids = [(6, 0, compatible.ids)]
                warning_message = (
                    'A make-up enrollment can include subjects from one Major and one year level only. '
                    'Selections from other Majors or year levels were removed.'
                )
                lines = compatible
            if not lines:
                record.failed_subject_line_id = False
                record.line_ids = [(5, 0, 0)]
                continue

            record.major_id = selected_major
            record.major_price = record._get_current_major_fee_amount()
            if selected_major and selected_major.currency_id:
                record.currency_id = selected_major.currency_id
            record.failed_subject_line_id = lines[0] if len(lines) == 1 else False
            record._set_default_makeup_term()
            if record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()

        result = {}
        if len(self) == 1 and self.is_makeup:
            result['domain'] = {
                'failed_subject_line_ids': [
                    ('id', 'in', self.makeup_candidate_line_ids.ids),
                    ('major_id', '=', self.major_id.id or False),
                ],
                'term_id': [('id', 'in', self._get_student_makeup_terms().ids)],
            }
        if warning_message:
            result['warning'] = {
                'title': 'Make-up subject selection',
                'message': warning_message,
            }
        return result

    @api.onchange('term_id', 'shift', 'class_id', 'major_id', 'is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids')
    def _onchange_term_shift_class_or_makeup(self):
        for record in self:
            if record.is_makeup:
                if not record.major_id and len(record.makeup_major_ids) == 1:
                    record.major_id = record.makeup_major_ids[0]
                    record.major_price = record._get_current_major_fee_amount()
                    if record.major_id.currency_id:
                        record.currency_id = record.major_id.currency_id
                record._set_makeup_term_domain()
                if record._get_makeup_failed_lines():
                    record._set_default_makeup_term()
                    source_subjects = record._get_makeup_subjects()
                    source_major = source_subjects[:1].major_id if source_subjects else False
                    if source_major and not record.major_id:
                        record.major_id = source_major
                        record.major_price = record._get_current_major_fee_amount()
            elif record.student_id and not record.term_id:
                record.term_id = record._get_next_term_for_student(record.student_id, record.major_id)

            if record.term_id and record.shift and record.class_id:
                record._prepare_subject_lines()
            elif not record.class_id or not record.shift or not record.term_id:
                record.line_ids = [(5, 0, 0)]
            if record.major_id:
                record.major_price = record._get_current_major_fee_amount()

    def _get_makeup_subject(self):
        '''Compatibility helper returning the first selected make-up subject.'''
        self.ensure_one()
        subjects = self._get_makeup_subjects()
        return subjects[:1]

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

        selected_lines = self._get_makeup_failed_lines()
        failed_lines = selected_lines or school_student._get_unresolved_failed_lines()
        if self.major_id:
            failed_lines = failed_lines.filtered(lambda line: line.major_id == self.major_id)
        selected_subjects = self._get_makeup_subjects() if selected_lines else self.env['enroll.subject']
        selected_years = set(selected_subjects.mapped('year_level'))
        terms = self.env['enroll.term']
        for line in failed_lines:
            subject = self._get_makeup_subject_for_line(line)
            if not subject:
                continue
            if selected_years and subject.year_level not in selected_years:
                continue
            term = self._get_term_for_score_line(line)
            if term and term.year_level == subject.year_level:
                terms |= term
        return terms

    @api.depends('student_id', 'student_id.school_student_id', 'is_makeup', 'major_id', 'failed_subject_line_id', 'failed_subject_line_ids')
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
        'student_id.enrollment_ids.enroll_duration',
        'student_id.enrollment_ids.term_id.academic_year',
        'student_id.enrollment_ids.term_id.semester',
        'major_id',
        'student_id.enrollment_ids.major_id',
    )
    def _compute_eligible_term_ids(self):
        for record in self:
            record.eligible_term_ids = (
                record._get_eligible_regular_terms(record.student_id, record.major_id)
                if record.student_id and not record.is_makeup
                else self.env['enroll.term']
            )

    def _get_eligible_regular_terms(self, student, major=None, exclude_id=None):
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
        # Each major has its own enrollment/receipt, so the same term may be
        # selected for a second major without duplicating the first major.
        major = major or (self.major_id if len(self) == 1 else False)
        if major:
            enrollment_domain.append(('major_id', '=', major.id))
        # When computing a form's own dropdown, don't let its current term
        # exclude itself from the available choices.
        current_id = exclude_id or (self.id if len(self) == 1 and isinstance(self.id, int) else False)
        if current_id:
            enrollment_domain.append(('id', '!=', current_id))
        regular_enrollments = self.search(enrollment_domain)
        taken_term_ids = set(regular_enrollments.mapped('term_id').ids)

        # A One Year regular enrollment beginning in Semester 1 covers both
        # semesters of the same academic year and year level for this Major.
        # Keep rejected records out of the coverage set (the domain above
        # already excludes them), and never apply this rule to make-up records.
        covered_semester_keys = set()
        if major:
            covered_semester_keys = {
                (enrollment.term_id.academic_year, enrollment.term_id.year_level)
                for enrollment in regular_enrollments
                if (
                    enrollment.enroll_duration == 'full_year'
                    and enrollment.term_id
                    and enrollment.term_id.semester == '1'
                )
            }

        dated_enrollments = regular_enrollments.filtered(
            lambda enrollment: enrollment.term_id.start_date
        )
        latest_enrollment = max(
            dated_enrollments,
            key=lambda enrollment: (enrollment.term_id.start_date, enrollment.id),
            default=False,
        )

        if major:
            # Academic progression belongs to each Major, not the student's
            # single legacy year-level field. Two Majors can therefore progress
            # independently while sharing the same student profile.
            if latest_enrollment:
                target_year = int(latest_enrollment.term_id.year_level)
                if latest_enrollment.term_id.semester == '2':
                    target_year += 1
            else:
                target_year = 1
            if target_year > min(major.duration_years, 4):
                return Term
            domain = [
                ('active', '=', True),
                ('year_level', '=', str(target_year)),
                ('end_date', '>=', today),
            ]
        else:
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
        return terms.filtered(
            lambda term: (
                term.id not in taken_term_ids
                and not (
                    term.semester == '2'
                    and (term.academic_year, term.year_level) in covered_semester_keys
                )
            )
        )

    @api.onchange('is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids', 'student_id', 'major_id')
    def _onchange_makeup_domains(self):
        self.ensure_one()
        subjects = self._get_makeup_subjects() if self.is_makeup else self.env['enroll.subject']
        class_domain = [('active', '=', True)]
        selected_years = set(subjects.mapped('year_level'))
        if selected_years:
            class_domain.append(('year_level', '=', next(iter(selected_years))))
        elif self.term_year_level:
            class_domain.append(('year_level', '=', self.term_year_level))
        if self.major_id:
            class_domain += ['|', ('major_id', '=', False), ('major_id', '=', self.major_id.id)]

        domains = {'class_id': class_domain}
        if self.is_makeup:
            terms = self._get_student_makeup_terms()
            term_domain = [('id', 'in', terms.ids)]
            if terms and (not self.term_id or self.term_id.id not in terms.ids):
                self.term_id = terms[:1]
            elif not terms:
                self.term_id = False
            domains['term_id'] = term_domain
            domains['failed_subject_line_ids'] = [
                ('id', 'in', self.makeup_candidate_line_ids.ids),
                ('major_id', '=', self.major_id.id or False),
            ]
        else:
            eligible_terms = (
                self._get_eligible_regular_terms(self.student_id, self.major_id)
                if self.student_id else self.env['enroll.term']
            )
            domains['term_id'] = [('id', 'in', eligible_terms.ids)]
        return {'domain': domains}

    def _set_makeup_term_domain(self):
        self.ensure_one()
        terms = self._get_student_makeup_terms()
        return {'domain': {'term_id': [('id', 'in', terms.ids)]}}

    def _set_default_makeup_term(self):
        self.ensure_one()
        failed_lines = self._get_makeup_failed_lines()
        if not self.is_makeup or not failed_lines:
            return
        terms = self._get_student_makeup_terms()
        original_term = self._get_term_for_score_line(failed_lines[0])
        if original_term and original_term in terms:
            self.term_id = original_term
        elif self.term_id not in terms:
            self.term_id = terms[:1] or False

    @api.constrains('student_id', 'term_id', 'is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids')
    def _check_duplicate_term(self):
        for record in self:
            if not record.student_id or not record.term_id:
                continue
            if record.is_makeup:
                failed_lines = record._get_makeup_failed_lines()
                if not failed_lines:
                    continue
                other_makeups = self.search([
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('term_id', '=', record.term_id.id),
                    ('is_makeup', '=', True),
                    ('status', '!=', 'rejected'),
                ])
                for other in other_makeups:
                    if failed_lines & other._get_makeup_failed_lines():
                        raise ValidationError(
                            'One or more selected failed subjects already have a make-up enrollment for this term.'
                        )
            else:
                duplicate_domain = [
                    ('id', '!=', record.id),
                    ('student_id', '=', record.student_id.id),
                    ('term_id', '=', record.term_id.id),
                    ('is_makeup', '=', False),
                    ('status', '!=', 'rejected'),
                ]
                if record.major_id:
                    duplicate_domain.append(('major_id', '=', record.major_id.id))
                duplicate = self.search(duplicate_domain, limit=1)
                if duplicate:
                    raise ValidationError(
                        'This student already has a regular enrollment for this academic term.'
                    )

    @api.constrains('student_id', 'major_id', 'term_id', 'enroll_duration', 'is_makeup', 'status')
    def _check_full_year_semester_coverage(self):
        """Prevent charging a second-semester fee already covered by One Year.

        A non-rejected One Year regular enrollment in Semester 1 covers
        Semester 2 for the same student, Major, academic year and year level.
        The check is symmetric so an existing Semester 2 enrollment also
        prevents changing/creating the first-semester record to One Year.
        """
        for record in self:
            if (
                not record.student_id
                or not record.major_id
                or not record.term_id
                or record.is_makeup
                or record.status == 'rejected'
            ):
                continue

            term = record.term_id
            same_student_major = [
                ('student_id', '=', record.student_id.id),
                ('major_id', '=', record.major_id.id),
                ('is_makeup', '=', False),
                ('status', '!=', 'rejected'),
                ('id', '!=', record.id),
                ('term_id.academic_year', '=', term.academic_year),
                ('term_id.year_level', '=', term.year_level),
            ]

            if record.enroll_duration == 'full_year' and term.semester == '1':
                second_semester_enrollment = self.search(
                    same_student_major + [('term_id.semester', '=', '2')],
                    limit=1,
                )
                if second_semester_enrollment:
                    raise ValidationError(
                        'This student already has a Semester 2 enrollment for this Major and academic year. '
                        'The enrollment cannot be changed to One Year because that would overlap with an existing enrollment.'
                    )

            if term.semester == '2':
                covering_full_year = self.search(
                    same_student_major + [
                        ('term_id.semester', '=', '1'),
                        ('enroll_duration', '=', 'full_year'),
                    ],
                    limit=1,
                )
                if covering_full_year:
                    raise ValidationError(
                        'This student already selected One Year for Semester 1 of this Major and academic year. '
                        'That payment covers Semester 2, so a separate Semester 2 enrollment is not allowed.'
                    )

    @api.constrains('student_id', 'term_id', 'class_id', 'major_id', 'is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids')
    def _check_makeup_details(self):
        for record in self:
            if not record.is_makeup:
                if record.class_id and record.major_id and record.class_id.major_id and record.class_id.major_id != record.major_id:
                    raise ValidationError('The selected classroom is assigned to a different major.')
                if record.class_id and record.term_id and record.class_id.year_level != record.term_id.year_level:
                    raise ValidationError(
                        'The selected class year must match the academic term year.'
                    )
                continue

            failed_lines = record._get_makeup_failed_lines()
            if not failed_lines:
                continue

            selected_subjects = record.env['enroll.subject']
            selected_majors = set()
            selected_years = set()
            eligible_failed_lines = (
                record.school_student_id._get_unresolved_failed_lines()
                if record.school_student_id else record.env['school.student.score.line']
            )
            for failed_line in failed_lines:
                if failed_line not in eligible_failed_lines:
                    raise ValidationError(
                        'Only the latest unresolved failed attempt for a subject can be selected for make-up enrollment.'
                    )
                if not failed_line.is_graded or failed_line.score >= 50:
                    raise ValidationError(
                        'Only finalized subjects with scores below 50 can be retaken.'
                    )
                if failed_line.score_id.student_id.enrollment_student_id != record.student_id.id:
                    raise ValidationError(
                        'Every selected failed subject must belong to this student.'
                    )
                subject = record._get_makeup_subject_for_line(failed_line)
                if not subject:
                    raise ValidationError(
                        'A failed subject could not be matched to an active enrollment subject.'
                    )
                selected_subjects |= subject
                selected_majors.add(subject.major_id.id if subject.major_id else 0)
                selected_years.add(subject.year_level)

            if len(selected_majors) > 1:
                raise ValidationError(
                    'A make-up enrollment can contain subjects from one Major only. Create a separate make-up enrollment for another Major.'
                )
            if record.major_id and selected_majors and selected_majors != {record.major_id.id}:
                raise ValidationError('All selected failed subjects must belong to the selected Major.')
            if len(selected_years) > 1:
                raise ValidationError(
                    'Selected make-up subjects must belong to the same academic year level. Create separate make-up enrollments for different year levels.'
                )
            if record.term_id and selected_years and record.term_id.year_level not in selected_years:
                raise ValidationError(
                    'Choose an academic term matching the selected failed subjects year level.'
                )
            if record.class_id and selected_years and record.class_id.year_level not in selected_years:
                raise ValidationError(
                    'Choose a class matching the selected failed subjects year level.'
                )
            if record.class_id and record.class_id.major_id and record.major_id and record.class_id.major_id != record.major_id:
                raise ValidationError('The selected classroom belongs to a different Major.')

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

    @api.constrains('student_id', 'major_id', 'status', 'is_makeup')
    def _check_max_two_active_majors(self):
        active_statuses = ('submitted', 'approved', 'enrolled')
        for record in self:
            if not record.student_id or record.is_makeup or record.status not in active_statuses:
                continue
            active = self.search([
                ('student_id', '=', record.student_id.id),
                ('is_makeup', '=', False),
                ('status', 'in', list(active_statuses)),
                ('major_id', '!=', False),
            ])
            major_ids = set(active.mapped('major_id').ids)
            if len(major_ids) > 2:
                raise ValidationError('A student can be actively enrolled in a maximum of two majors.')
            if record.major_id and len(active.filtered(lambda item: item.major_id == record.major_id)) > 1:
                raise ValidationError('This student already has an active enrollment for this major.')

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

    def _refresh_latest_for_students(self, student_ids):
        """Recalculate the latest regular/make-up row for each affected student."""
        student_ids = sorted({int(item) for item in (student_ids or []) if item})
        if not student_ids:
            return
        self.flush_model(['student_id', 'is_makeup', 'enrollment_date'])
        self.env.cr.execute("""
            WITH ranked AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY student_id, is_makeup
                           ORDER BY enrollment_date DESC NULLS LAST, id DESC
                       ) AS row_number
                  FROM enroll_enrollment
                 WHERE student_id = ANY(%s)
            )
            UPDATE enroll_enrollment AS enrollment
               SET is_latest_for_student = (ranked.row_number = 1)
              FROM ranked
             WHERE enrollment.id = ranked.id
               AND enrollment.is_latest_for_student IS DISTINCT FROM (ranked.row_number = 1)
        """, (student_ids,))
        self.invalidate_model(['is_latest_for_student'])

    @api.model_create_multi
    def create(self, vals_list):
        protected_payment_fields = {
            'payment_confirmed', 'payment_confirmed_at', 'payment_confirmed_by',
        }
        if not self.env.su and any(protected_payment_fields.intersection(vals) for vals in vals_list):
            raise AccessError('Payment confirmation can only be changed through the authorized confirmation actions.')
        for vals in vals_list:
            # Keep the legacy single-failure field synchronized for integrations
            # while the form uses the multi-select field.
            if vals.get('failed_subject_line_ids'):
                selected_ids = self._many2many_command_ids(vals['failed_subject_line_ids'])
                if selected_ids and not vals.get('failed_subject_line_id'):
                    vals['failed_subject_line_id'] = selected_ids[0]
            elif vals.get('failed_subject_line_id'):
                vals['failed_subject_line_ids'] = [(6, 0, [vals['failed_subject_line_id']])]

            # Enrollment reference
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'enroll.enrollment'
                ) or 'New'

            # Makeup enrollment inherits the major of the failed subject.
            if vals.get('is_makeup') and not vals.get('major_id'):
                selected_ids = self._many2many_command_ids(vals.get('failed_subject_line_ids'))
                legacy_id = vals.get('failed_subject_line_id')
                if not selected_ids and legacy_id:
                    selected_ids = [legacy_id]
                failed_line = self.env['school.student.score.line'].browse(selected_ids[:1]).exists()
                if failed_line:
                    source_subject = (
                        failed_line.subject_id.enroll_subject_id
                        if failed_line.subject_id else False
                    )
                    source_major = failed_line.major_id or (
                        source_subject.major_id if source_subject else False
                    )
                    if source_major:
                        vals['major_id'] = source_major.id

            if not vals.get('is_makeup') and not vals.get('major_id'):
                raise ValidationError('Select a major for this enrollment. Create one enrollment record for each major.')

            if vals.get('major_id'):
                major = self.env['enroll.major'].browse(vals['major_id']).exists()
                if vals.get('is_makeup'):
                    selected_ids = self._many2many_command_ids(vals.get('failed_subject_line_ids'))
                    if not selected_ids and vals.get('failed_subject_line_id'):
                        selected_ids = [vals['failed_subject_line_id']]
                    failed_lines = self.env['school.student.score.line'].browse(selected_ids).exists()
                    vals['major_price'] = self._calculate_makeup_major_price(major, failed_lines)
                elif 'major_price' not in vals or vals.get('enroll_duration') in ('one_semester', 'full_year'):
                    base_price = major.price if major else 0.0
                    if vals.get('enroll_duration') == 'full_year':
                        base_price *= 2
                    currency = major.currency_id if major else False
                    vals['major_price'] = currency.round(base_price) if currency else base_price
                if major and major.currency_id:
                    vals['currency_id'] = major.currency_id.id
            if vals.get('major_id'):
                major = self.env['enroll.major'].browse(vals['major_id']).exists()
                if major:
                    if 'currency_id' not in vals and major.currency_id:
                        vals['currency_id'] = major.currency_id.id
                    if 'books_cost' not in vals:
                        vals['books_cost'] = 0.0
                    if 'dormitory_cost' not in vals:
                        vals['dormitory_cost'] = major.dormitory_price if major.dormitory_available else 0.0

            # Enrollment date
            if not vals.get('enrollment_date'):
                vals['enrollment_date'] = fields.Date.context_today(self)

            # Academic term: makeup enrollments use a term matching the failed subject.
            if not vals.get('term_id') and vals.get('student_id'):
                student = self.env['enroll.student'].browse(vals['student_id'])
                selected_ids = self._many2many_command_ids(vals.get('failed_subject_line_ids'))
                if not selected_ids and vals.get('failed_subject_line_id'):
                    selected_ids = [vals['failed_subject_line_id']]
                if student.exists() and vals.get('is_makeup') and selected_ids:
                    failed_line = self.env['school.student.score.line'].browse(selected_ids[:1]).exists()
                    subject = False
                    if failed_line:
                        subject = failed_line.subject_id.enroll_subject_id if failed_line.subject_id else False
                    if not subject and failed_line and failed_line.subject_code:
                        domain = [('code', '=', failed_line.subject_code), ('active', '=', True)]
                        if failed_line.major_id:
                            domain.append(('major_id', '=', failed_line.major_id.id))
                        subject = self.env['enroll.subject'].search(domain, limit=1)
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
                elif student.exists() and not vals.get('is_makeup'):
                    term = self._get_next_term_for_student(student, self.env['enroll.major'].browse(vals.get('major_id')).exists() if vals.get('major_id') else False)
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
        records._refresh_latest_for_students(records.mapped('student_id').ids)
        return records

    def write(self, vals):
        vals = dict(vals)
        protected_payment_fields = {
            'payment_confirmed', 'payment_confirmed_at', 'payment_confirmed_by',
        }
        if not self.env.su and protected_payment_fields.intersection(vals):
            raise AccessError('Payment confirmation can only be changed through the authorized confirmation actions.')
        latest_fields = {'student_id', 'is_makeup', 'enrollment_date'}
        refresh_latest = bool(latest_fields.intersection(vals))
        affected_student_ids = set(self.mapped('student_id').ids) if refresh_latest else set()
        if 'failed_subject_line_ids' in vals:
            selected_ids = self._many2many_command_ids(vals['failed_subject_line_ids'])
            vals['failed_subject_line_id'] = selected_ids[0] if selected_ids else False
        elif 'failed_subject_line_id' in vals:
            vals['failed_subject_line_ids'] = [(6, 0, [vals['failed_subject_line_id']] if vals['failed_subject_line_id'] else [])]
        if 'book_line_ids' in vals and 'major_id' not in vals:
            vals.setdefault('books_required', False)
            vals.setdefault('books_cost', 0.0)
        if 'major_id' in vals:
            major = self.env['enroll.major'].browse(vals['major_id']).exists() if vals.get('major_id') else False
            if 'major_price' not in vals:
                vals['major_price'] = major.price if major else 0.0
            if major and major.currency_id:
                vals['currency_id'] = major.currency_id.id
            # A Major change resets optional selections and copies its configured
            # rates. Explicit values passed by an import/API are respected.
            if 'books_required' not in vals:
                vals['books_required'] = False
            if 'book_line_ids' not in vals:
                vals['book_line_ids'] = [(5, 0, 0)]
            if 'dormitory_required' not in vals:
                vals['dormitory_required'] = False
            if 'books_cost' not in vals:
                vals['books_cost'] = 0.0
            if 'dormitory_cost' not in vals:
                vals['dormitory_cost'] = major.dormitory_price if major and major.dormitory_available else 0.0
        if 'class_id' in vals:
            class_record = self.env['school.classroom'].browse(vals['class_id']).exists() if vals['class_id'] else False
            vals['teacher_id'] = class_record.teacher_id.id if class_record and class_record.teacher_id else False

        result = super().write(vals)

        price_refresh_fields = {
            'major_id', 'is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids',
            'enroll_duration',
        }
        if price_refresh_fields.intersection(vals):
            for enrollment in self:
                if enrollment.status not in ('draft', 'submitted'):
                    continue
                updated_fee = enrollment._get_current_major_fee_amount()
                if enrollment.major_price != updated_fee:
                    # Bypass this override to avoid recursively re-running write().
                    super(EnrollmentEnrollment, enrollment).write({'major_price': updated_fee})

        refresh_fields = {
            'class_id', 'teacher_id', 'shift', 'term_id', 'major_id',
            'is_makeup', 'failed_subject_line_id', 'failed_subject_line_ids',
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

        if refresh_latest:
            affected_student_ids.update(self.mapped('student_id').ids)
            self._refresh_latest_for_students(affected_student_ids)

        return result

    def unlink(self):
        affected_student_ids = set(self.mapped('student_id').ids)
        result = super().unlink()
        self._refresh_latest_for_students(affected_student_ids)
        return result

    def action_submit(self):
        for record in self:

            if record.status != 'draft':
                raise UserError(
                    'Only draft enrollments can be submitted.'
                )

            # Reprice older unsubmitted make-up drafts under the current rule.
            if record.is_makeup:
                record.major_price = record._get_current_major_fee_amount()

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

            if not record.is_makeup and not record.major_id:
                raise UserError('Select the major for this enrollment.')

            if record.class_id and record.major_id and record.class_id.major_id and record.class_id.major_id != record.major_id:
                raise UserError('The selected classroom belongs to a different major.')

            if not record.class_id:
                raise UserError('Select a class before submitting the enrollment.')

            if not record.line_ids:
                raise UserError(
                    'No subjects were assigned from this class timetable. '
                    'Configure the class schedule and assign its subjects first.'
                )

            if record.is_makeup and not record._get_makeup_failed_lines():
                raise UserError('Select at least one failed subject this enrollment will retake.')

            if record.is_makeup:
                retake_subjects = record._get_makeup_subjects()
                if set(record.line_ids.mapped('subject_id').ids) != set(retake_subjects.ids):
                    raise UserError(
                        'A make-up enrollment must contain exactly the selected failed subjects from one Major.'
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

            # Reprice older submitted make-up records before approval.
            if record.is_makeup:
                record.major_price = record._get_current_major_fee_amount()

            record.student_id._create_school_student()

            record.status = 'approved'
            record.student_id._sync_status_from_enrollments()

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
                    'graduated',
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
            record.student_id._sync_status_from_enrollments()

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

            # Only Semester 2 closes an academic year. Progression is tracked
            # from this student's history for the selected Major, rather than
            # incrementing one shared year-level for every Major.
            if record.term_id.semester != '2':
                raise UserError(
                    'Only a Semester 2 enrollment can be completed '
                    'and advance this Major to the next year.'
                )

            record.status = 'completed'
            record._refresh_student_year_level()

            major_duration = record.major_id.duration_years if record.major_id else 4
            is_final_major_year = int(record.term_id.year_level) >= major_duration
            if is_final_major_year:
                unfinished = self.search_count([
                    ('student_id', '=', record.student_id.id),
                    ('is_makeup', '=', False),
                    ('status', 'in', ['draft', 'submitted', 'approved', 'enrolled']),
                ])
                if not unfinished:
                    # Graduate only after every recorded regular Major has
                    # reached its completed state. A second active Major keeps
                    # the student enrolled.
                    record.student_id.status = 'graduated'

    def _refresh_student_year_level(self):
        """Keep the legacy student year field as the highest active Major stage."""
        self.ensure_one()
        if not self.student_id:
            return
        enrollments = self.search([
            ('student_id', '=', self.student_id.id),
            ('is_makeup', '=', False),
            ('status', 'in', ['enrolled', 'completed']),
            ('term_id', '!=', False),
        ])
        latest_by_major = {}
        for enrollment in enrollments:
            major_key = enrollment.major_id.id or 0
            previous = latest_by_major.get(major_key)
            order = (enrollment.term_id.start_date or fields.Date.today(), enrollment.id)
            previous_order = (
                previous.term_id.start_date or fields.Date.today(), previous.id
            ) if previous else None
            if not previous or order > previous_order:
                latest_by_major[major_key] = enrollment

        progress_levels = []
        for enrollment in latest_by_major.values():
            level = int(enrollment.term_id.year_level)
            duration = enrollment.major_id.duration_years if enrollment.major_id else 4
            if enrollment.status == 'completed' and enrollment.term_id.semester == '2' and level < duration:
                level += 1
            progress_levels.append(level)
        if progress_levels:
            self.student_id.year_level = str(max(1, min(4, max(progress_levels))))

    def _sync_subjects_to_school(self):
        """Reconcile a student's complete Major/year curriculum to School System.

        Each distinct ``enroll.subject`` must have its own school snapshot and
        score line. Legacy snapshots are reused only when both their code and
        name identify one unambiguous orphan record; matching by code alone can
        accidentally merge several subjects into one record.
        """
        SchoolStudentSubject = self.env['school.student.subject'].sudo()
        SchoolStudentScore = self.env['school.student.score'].sudo()
        SchoolStudentScoreLine = self.env['school.student.score.line'].sudo()
        EnrollmentSubject = self.env['enroll.subject'].sudo()
        Schedule = self.env['enroll.schedule'].sudo()

        for enrollment in self.sudo():
            school_student = enrollment.school_student_id.exists()
            if not school_student:
                school_student = self.env['school.student'].sudo().browse(
                    enrollment.student_id.school_student_id
                ).exists()
            if not school_student:
                continue

            score_record = SchoolStudentScore.search(
                [('student_id', '=', school_student.id)], limit=1,
            )
            if not score_record:
                score_record = SchoolStudentScore.create({'student_id': school_student.id})

            # Make-up subjects stay in their selected class. Regular subject
            # snapshots follow the student's current School System classroom.
            target_class = (
                enrollment.class_id
                if enrollment.is_makeup or enrollment.status == 'completed'
                else (school_student.class_id or enrollment.class_id)
            )
            target_major = enrollment.major_id or (
                target_class.major_id if target_class else False
            )
            if not target_major:
                line_majors = enrollment.line_ids.mapped('subject_id.major_id').filtered(lambda item: item)
                target_major = line_majors[:1]

            # The academic term is the source of truth for the curriculum year.
            # Classroom year can be stale after progression or a manual class move.
            target_year = (
                enrollment.term_id.year_level
                if enrollment.term_id and enrollment.term_id.year_level
                else (target_class.year_level if target_class else False)
            )

            timetables = Schedule.search([
                ('classroom_id', '=', target_class.id if target_class else False),
                ('shift', '=', enrollment.shift),
                ('active', '=', True),
            ], order='id') if target_class and enrollment.shift else Schedule.browse()
            timetable_slots = timetables.mapped('slot_ids')

            if enrollment.is_makeup:
                # Make-up enrollments are intentionally limited to failed subjects.
                subjects = enrollment.line_ids.mapped('subject_id').filtered('active')
            else:
                subjects = EnrollmentSubject.browse()

                # 1) Complete active Major curriculum for the enrollment's year.
                if target_major:
                    curriculum_domain = [
                        ('active', '=', True),
                        ('major_id', '=', target_major.id),
                    ]
                    if target_year:
                        curriculum_domain.append(('year_level', '=', target_year))
                    curriculum_subjects = EnrollmentSubject.search(
                        curriculum_domain, order='code, name, id',
                    )
                    # If the Major has no records assigned to this exact year,
                    # use its complete active catalogue. This also repairs older
                    # curriculum rows whose year_level was left inconsistent.
                    if not curriculum_subjects and target_year:
                        curriculum_subjects = EnrollmentSubject.search([
                            ('active', '=', True),
                            ('major_id', '=', target_major.id),
                        ], order='year_level, code, name, id')
                    subjects |= curriculum_subjects

                # 2) Include subjects assigned to all schedules for the class/shift.
                scheduled_subjects = timetable_slots.mapped('subject_id').filtered(
                    lambda subject: (
                        subject.active
                        and (not target_major or not subject.major_id or subject.major_id == target_major)
                        and (not target_year or not subject.year_level or subject.year_level == target_year)
                    )
                )
                subjects |= scheduled_subjects

                # 3) Keep valid subject lines from older enrollment records.
                line_subjects = enrollment.line_ids.mapped('subject_id').filtered(
                    lambda subject: (
                        subject.active
                        and (not target_major or not subject.major_id or subject.major_id == target_major)
                        and (not target_year or not subject.year_level or subject.year_level == target_year)
                    )
                )
                subjects |= line_subjects

                # If no year-matched subjects exist, use the active Major catalogue
                # rather than silently producing an incomplete one-line score list.
                if not subjects and target_major:
                    subjects = EnrollmentSubject.search([
                        ('active', '=', True),
                        ('major_id', '=', target_major.id),
                    ], order='year_level, code, name, id')

            subjects = subjects.filtered('active').sorted(
                key=lambda subject: (subject.year_level or '', subject.code or '', subject.name or '', subject.id)
            )

            # Keep one current snapshot set per student/Major/attempt type.
            if target_major:
                prior_snapshots = SchoolStudentSubject.search([
                    ('student_id', '=', school_student.id),
                    ('major_id', '=', target_major.id),
                    ('is_makeup', '=', enrollment.is_makeup),
                    ('active', '=', True),
                    ('enrollment_id', '!=', enrollment.id),
                ])
                if prior_snapshots:
                    prior_snapshots.write({'active': False})

            all_student_subjects = SchoolStudentSubject.with_context(active_test=False)
            current_snapshots = all_student_subjects.search([
                ('student_id', '=', school_student.id),
                ('enrollment_id', '=', enrollment.id),
            ])
            if current_snapshots:
                current_snapshots.write({'active': False})

            for subject in subjects:
                matching_lines = enrollment.line_ids.filtered(
                    lambda line: line.subject_id == subject
                )
                line = matching_lines[:1]
                slots = timetable_slots.filtered(
                    lambda slot: slot.subject_id == subject
                ).sorted(key=lambda slot: (slot.day_order, slot.start_time, slot.id))

                # If a schedule is archived, use the original line's saved slots.
                if not slots and line:
                    slots = line.schedule_slot_id.sorted(
                        key=lambda slot: (slot.day_order, slot.start_time, slot.id)
                    )

                if slots:
                    schedule_display = '\n'.join(
                        '%s — %s' % (
                            slot.name or '',
                            slot.teacher_id.name if slot.teacher_id else 'Teacher not assigned',
                        )
                        for slot in slots
                    )
                    subject_teacher = slots.mapped('teacher_id')[:1]
                else:
                    schedule_display = (line.schedule_display or '') if line else ''
                    subject_teacher = line.teacher_id if line else False

                # Prefer source-subject identity. Adopt a legacy orphan only when
                # code AND name match exactly and the candidate is unambiguous.
                school_subject = all_student_subjects.search([
                    ('student_id', '=', school_student.id),
                    ('enrollment_id', '=', enrollment.id),
                    ('enroll_subject_id', '=', subject.id),
                ], limit=1)
                if not school_subject and subject.code and subject.name:
                    legacy_candidates = all_student_subjects.search([
                        ('student_id', '=', school_student.id),
                        ('enrollment_id', '=', enrollment.id),
                        ('enroll_subject_id', '=', False),
                        ('subject_code', '=', subject.code),
                        ('subject_name', '=', subject.name),
                    ], limit=2)
                    if len(legacy_candidates) == 1:
                        school_subject = legacy_candidates

                subject_values = {
                    'student_id': school_student.id,
                    'subject_code': subject.code,
                    'subject_name': subject.name,
                    'term_name': enrollment.term_id.name if enrollment.term_id else '',
                    'teacher_id': subject_teacher.id if subject_teacher else False,
                    'schedule_display': schedule_display,
                    'enroll_subject_id': subject.id,
                    'class_id': target_class.id if target_class else False,
                    'shift': enrollment.shift,
                    'enrollment_id': enrollment.id,
                    'is_makeup': enrollment.is_makeup,
                    'active': True,
                }
                if school_subject:
                    school_subject.write(subject_values)
                else:
                    school_subject = SchoolStudentSubject.create(subject_values)

                score_line = SchoolStudentScoreLine.search([
                    ('score_id', '=', score_record.id),
                    ('subject_id', '=', school_subject.id),
                ], limit=1)
                if not score_line:
                    SchoolStudentScoreLine.create({
                        'score_id': score_record.id,
                        'subject_id': school_subject.id,
                    })

    @api.model
    def _sync_active_school_subject_snapshots(self, classroom=None, shift=None):
        """Repair active student curriculum snapshots before attendance is shown."""
        domain = [
            ('status', 'in', ['approved', 'enrolled', 'completed']),
        ]
        if shift:
            domain.append(('shift', '=', shift))
        if classroom:
            # Match the same target-class rules used below, but let PostgreSQL
            # exclude unrelated enrollments before loading records.
            class_domain = Domain.OR([
                [
                    ('class_id', '=', classroom.id),
                    ('is_makeup', '=', True),
                ],
                [
                    ('class_id', '=', classroom.id),
                    ('status', '=', 'completed'),
                ],
                [
                    ('is_makeup', '=', False),
                    '|',
                    ('student_id.current_class_id', '=', classroom.id),
                    '&',
                    ('student_id.current_class_id', '=', False),
                    ('class_id', '=', classroom.id),
                ],
            ])
            domain = Domain.AND([domain, class_domain])

        Enrollment = self.sudo().with_context(active_test=False)
        enrollments = Enrollment.search(
            domain, order='enrollment_date asc, id asc'
        )
        # Recompute the stored bridge from Enroll Student to School Student
        # before syncing. This repairs older rows whose link was stale/missing.
        if enrollments:
            enrollments._compute_school_student_id()
        enrollments = enrollments.filtered(lambda item: item.school_student_id)
        for enrollment in enrollments:
            student = enrollment.school_student_id
            target_class = (
                enrollment.class_id
                if enrollment.is_makeup or enrollment.status == 'completed'
                else (student.class_id or enrollment.class_id)
            )
            if classroom and target_class != classroom:
                continue
            # Score lines are curriculum records and must exist even when a
            # classroom has not yet been assigned. Attendance will wait for class.
            enrollment._sync_subjects_to_school()
        return True

    @api.model
    def _get_next_term_for_student(self, student, major=None):
        """Return the first currently eligible regular-enrollment term for a Major."""
        terms = self._get_eligible_regular_terms(student, major)
        return terms[:1]

    def _prepare_subject_lines(self):
        self.ensure_one()
        if not self.term_id or not self.shift or not self.class_id:
            self.line_ids = [(5, 0, 0)]
            return

        if self.is_makeup:
            subjects = self._get_makeup_subjects()
            if not subjects:
                self.line_ids = [(5, 0, 0)]
                return
            selected_majors = subjects.mapped('major_id')
            selected_years = set(subjects.mapped('year_level'))
            if len(selected_majors) > 1 or len(selected_years) > 1:
                self.line_ids = [(5, 0, 0)]
                return
            if selected_majors and not self.major_id:
                self.major_id = selected_majors[0]
                self.major_price = self._get_current_major_fee_amount()
            if next(iter(selected_years)) != self.class_id.year_level:
                self.line_ids = [(5, 0, 0)]
                return
            if self.term_id.year_level not in selected_years:
                self.line_ids = [(5, 0, 0)]
                return
        else:
            if self.class_id.year_level != self.term_id.year_level:
                self.line_ids = [(5, 0, 0)]
                return
            subject_domain = [
                ('year_level', '=', self.term_id.year_level),
                ('active', '=', True),
            ]
            if self.major_id:
                subject_domain.append(('major_id', '=', self.major_id.id))
            subjects = self.env['enroll.subject'].search(subject_domain, order='code, id')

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



class EnrollmentBookLine(models.Model):
    _name = 'enroll.enrollment.book.line'
    _description = 'Enrollment Book Purchase'
    _rec_name = 'book_name'
    _order = 'year_level, book_name, id'

    _sql_constraints = [
        ('enrollment_book_unique', 'unique(enrollment_id, book_id)', 'A book can only be selected once per enrollment.'),
    ]

    enrollment_id = fields.Many2one(
        'enroll.enrollment', string='Enrollment', required=True,
        ondelete='cascade', index=True,
    )
    book_id = fields.Many2one(
        'enroll.major.book', string='Book', required=True,
        ondelete='restrict',
    )
    book_name = fields.Char(string='Book Name', required=True, readonly=True)
    price = fields.Monetary(
        string='Price', currency_field='currency_id', required=True,
        default=0.0, readonly=True,
    )
    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Available Year', required=True, readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='enrollment_id.currency_id',
        string='Currency', readonly=True,
    )

    @api.onchange('book_id')
    def _onchange_book_id(self):
        for line in self:
            if line.book_id:
                line.book_name = line.book_id.name
                line.price = line.book_id.price
                line.year_level = line.book_id.year_level
            else:
                line.book_name = False
                line.price = 0.0
                line.year_level = False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('book_id'):
                book = self.env['enroll.major.book'].browse(vals['book_id']).exists()
                if book:
                    # The catalogue is the source of truth at the moment the
                    # student adds the book; store a fee/name/year snapshot.
                    vals['book_name'] = book.name
                    vals['price'] = book.price
                    vals['year_level'] = book.year_level
        return super().create(vals_list)

    def write(self, vals):
        vals = dict(vals)
        if 'book_id' in vals and vals.get('book_id'):
            book = self.env['enroll.major.book'].browse(vals['book_id']).exists()
            if book:
                vals['book_name'] = book.name
                vals['price'] = book.price
                vals['year_level'] = book.year_level
        return super().write(vals)

    @api.constrains('enrollment_id', 'book_id', 'price', 'year_level')
    def _check_enrollment_book(self):
        for line in self:
            enrollment = line.enrollment_id
            if line.price < 0:
                raise ValidationError('Book prices cannot be negative.')
            if not enrollment or not line.book_id:
                continue
            if not enrollment.major_id or line.book_id.major_id != enrollment.major_id:
                raise ValidationError('Each selected book must belong to the enrollment Major.')
            if not enrollment.major_id.text_books_available:
                raise ValidationError('Books cannot be selected because Text Books Available is disabled for this Major.')
            if enrollment.term_id and line.year_level != enrollment.term_id.year_level:
                raise ValidationError('The selected book must be available for the enrolling term year.')
