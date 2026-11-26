from datetime import date

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class SchoolStudentCertificate(models.Model):
    _inherit = 'school.student'

    certificate_available = fields.Boolean(
        string='Annual Certificate Available',
        compute='_compute_certificate_available',
        help='True when at least one academic year is finished and every required subject has a finalized passing score.',
    )

    @api.depends(
        'enrollment_history_ids.status',
        'enrollment_history_ids.is_makeup',
        'enrollment_history_ids.enroll_duration',
        'enrollment_history_ids.term_id.academic_year',
        'enrollment_history_ids.term_id.year_level',
        'enrollment_history_ids.term_id.semester',
        'enrollment_history_ids.term_id.end_date',
        'score_ids.subject_score_ids.score',
        'score_ids.subject_score_ids.is_graded',
        'score_ids.subject_score_ids.subject_id.enroll_subject_id',
    )
    def _compute_certificate_available(self):
        for student in self:
            student.certificate_available = bool(
                student._get_eligible_certificate_enrollments()
            )

    def _get_eligible_certificate_enrollments(self):
        """Return one enrollment record for each completed Major/year certificate.

        A year is finished only after its Semester 2 term end date. Coverage is
        provided either by a One Year Semester 1 enrollment, or by a Semester 1
        enrollment plus a completed Semester 2 enrollment. Every subject in the
        enrolled year curriculum must have a finalized latest score of >= 50.
        """
        self.ensure_one()
        Enrollment = self.env['enroll.enrollment'].sudo()
        Term = self.env['enroll.term'].sudo()
        today = fields.Date.context_today(self)

        regular_enrollments = Enrollment.search([
            '|',
            ('school_student_id', '=', self.id),
            ('student_id.school_student_id', '=', self.id),
            ('is_makeup', '=', False),
            ('status', 'in', ['approved', 'enrolled', 'completed']),
            ('term_id', '!=', False),
            ('major_id', '!=', False),
        ], order='enrollment_date asc, id asc')

        grouped = {}
        for enrollment in regular_enrollments:
            term = enrollment.term_id
            key = (enrollment.major_id.id, term.academic_year, term.year_level)
            grouped.setdefault(key, Enrollment.browse())
            grouped[key] |= enrollment

        eligible = Enrollment.browse()
        for (major_id, academic_year, year_level), year_enrollments in grouped.items():
            year_end_term = Term.search([
                ('academic_year', '=', academic_year),
                ('year_level', '=', year_level),
                ('semester', '=', '2'),
            ], limit=1)
            if not year_end_term or not year_end_term.end_date or year_end_term.end_date > today:
                continue

            first_semester = year_enrollments.filtered(
                lambda item: item.term_id.semester == '1'
            )
            full_year = first_semester.filtered(
                lambda item: item.enroll_duration == 'full_year'
            )
            second_semester_completed = year_enrollments.filtered(
                lambda item: item.term_id.semester == '2' and item.status == 'completed'
            )

            candidate = False
            if full_year:
                candidate = full_year.sorted(
                    key=lambda item: (item.enrollment_date or date.min, item.id)
                )[-1]
            elif first_semester and second_semester_completed:
                candidate = second_semester_completed.sorted(
                    key=lambda item: (item.enrollment_date or date.min, item.id)
                )[-1]

            if candidate and self._get_year_certificate_data(candidate, check_only=True):
                eligible |= candidate

        return eligible

    def _get_year_certificate_data(self, enrollment, check_only=False):
        """Build the annual results for one certificate period; reject ineligible years."""
        self.ensure_one()
        Enrollment = self.env['enroll.enrollment'].sudo()
        Term = self.env['enroll.term'].sudo()
        Snapshot = self.env['school.student.subject'].sudo().with_context(active_test=False)
        ScoreLine = self.env['school.student.score.line'].sudo()

        if not enrollment or enrollment.is_makeup or not enrollment.term_id or not enrollment.major_id:
            if check_only:
                return False
            raise UserError(_('The selected enrollment cannot produce an annual certificate.'))

        term = enrollment.term_id
        year_end_term = Term.search([
            ('academic_year', '=', term.academic_year),
            ('year_level', '=', term.year_level),
            ('semester', '=', '2'),
        ], limit=1)
        today = fields.Date.context_today(self)
        if not year_end_term or not year_end_term.end_date or year_end_term.end_date > today:
            if check_only:
                return False
            raise UserError(_('This academic year has not finished yet.'))

        year_enrollments = Enrollment.search([
            '|',
            ('school_student_id', '=', self.id),
            ('student_id.school_student_id', '=', self.id),
            ('major_id', '=', enrollment.major_id.id),
            ('is_makeup', '=', False),
            ('status', 'in', ['approved', 'enrolled', 'completed']),
            ('term_id.academic_year', '=', term.academic_year),
            ('term_id.year_level', '=', term.year_level),
        ])
        first_semester = year_enrollments.filtered(
            lambda item: item.term_id.semester == '1'
        )
        full_year = first_semester.filtered(
            lambda item: item.enroll_duration == 'full_year'
        )
        second_semester_completed = year_enrollments.filtered(
            lambda item: item.term_id.semester == '2' and item.status == 'completed'
        )
        is_valid_full_year = enrollment in full_year
        is_valid_two_semester = (
            enrollment in second_semester_completed and bool(first_semester)
        )
        if not (is_valid_full_year or is_valid_two_semester):
            if check_only:
                return False
            raise UserError(_(
                'The student has not completed the required enrollment coverage for this academic year.'
            ))

        snapshots = Snapshot.search([
            ('student_id', '=', self.id),
            ('enrollment_id', 'in', year_enrollments.ids),
        ])
        required = {}
        for snapshot in snapshots:
            source_subject = snapshot.enroll_subject_id
            if source_subject:
                key = ('source', source_subject.id)
                item = required.setdefault(key, {
                    'subject': source_subject,
                    'code': source_subject.code or snapshot.subject_code or '',
                    'name': source_subject.name or snapshot.subject_name or '',
                })
            else:
                key = ('legacy', snapshot.subject_code or '', snapshot.subject_name or '')
                item = required.setdefault(key, {
                    'subject': False,
                    'code': snapshot.subject_code or '',
                    'name': snapshot.subject_name or '',
                })

        if not required:
            # Older enrollments may predate subject snapshots. Use the Major's
            # curriculum for that year as the required-subject source.
            curriculum = self.env['enroll.subject'].sudo().search([
                ('major_id', '=', enrollment.major_id.id),
                ('year_level', '=', term.year_level),
                ('active', '=', True),
            ], order='code, name, id')
            for subject in curriculum:
                required[('source', subject.id)] = {
                    'subject': subject,
                    'code': subject.code or '',
                    'name': subject.name or '',
                }

        if not required:
            if check_only:
                return False
            raise UserError(_('No subject curriculum was found for this academic year.'))

        all_lines = ScoreLine.search([
            ('score_id.student_id', '=', self.id),
            ('is_graded', '=', True),
        ])
        results = []
        for key, item in required.items():
            source_subject = item['subject']
            if source_subject:
                candidates = all_lines.filtered(
                    lambda line: line.enroll_subject_id == source_subject
                    and line.score is not False and line.score is not None
                )
            else:
                candidates = all_lines.filtered(
                    lambda line: (
                        not line.enroll_subject_id
                        and line.major_id == enrollment.major_id
                        and (line.subject_code or '') == item['code']
                        and (line.subject_name or '') == item['name']
                        and line.score is not False and line.score is not None
                    )
                )

            def attempt_order(line):
                source_enrollment = line.subject_id.enrollment_id if line.subject_id else False
                attempt_date = source_enrollment.enrollment_date if source_enrollment else False
                if not attempt_date and source_enrollment and source_enrollment.term_id:
                    attempt_date = source_enrollment.term_id.start_date
                return (attempt_date or date.min, line.id)

            latest = candidates.sorted(key=attempt_order)[-1:] if candidates else candidates
            if not latest or latest.score < 50:
                if check_only:
                    return False
                missing_or_failed = item['name'] or item['code'] or _('Unknown subject')
                raise UserError(_(
                    'The certificate is unavailable because %(subject)s does not have a finalized passing score (50 or higher).',
                    subject=missing_or_failed,
                ))

            score_line = latest
            results.append({
                'code': item['code'],
                'name': item['name'],
                'score': score_line.score,
                'grade': score_line.grade or '',
                'points': score_line.grade_points or 0.0,
                'is_makeup': bool(score_line.is_makeup),
            })

        if check_only:
            return True

        results.sort(key=lambda row: (row['code'], row['name']))
        average_score = sum(row['score'] for row in results) / len(results)
        gpa = sum(row['points'] for row in results) / len(results)
        year_labels = dict(term._fields['year_level'].selection)
        return {
            'student': self,
            'major': enrollment.major_id,
            'academic_year': term.academic_year,
            'year_level': year_labels.get(term.year_level, term.year_level),
            'completion_date': year_end_term.end_date,
            'issued_date': today,
            'subjects': results,
            'subject_count': len(results),
            'average_score': average_score,
            'gpa': gpa,
        }

    def action_open_certificate_wizard(self):
        self.ensure_one()
        user = self.env.user
        is_admin = (user.has_group('base.group_system') or user.has_group('school_system.group_school_admin'))
        is_student = user.has_group('school_system.group_school_student')
        if not is_admin and (not is_student or self.user_id != user):
            raise AccessError(_('You may only print a certificate for your own student profile.'))

        eligible = self._get_eligible_certificate_enrollments()
        if not eligible:
            raise UserError(_(
                'No annual certificate is available yet. The academic year must be finished and every required subject must have a finalized passing score.'
            ))

        wizard = self.env['school.student.certificate.wizard'].create({
            'school_student_id': self.id,
            'enrollment_id': eligible[0].id if len(eligible) == 1 else False,
        })
        view = self.env.ref('enroll_system.view_school_student_certificate_wizard_form')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Print Annual Certificate'),
            'res_model': 'school.student.certificate.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(view.id, 'form')],
            'target': 'new',
            'context': {'form_view_initial_mode': 'edit'},
        }


class SchoolStudentCertificateWizard(models.TransientModel):
    _name = 'school.student.certificate.wizard'
    _description = 'Print Annual Student Certificate'

    school_student_id = fields.Many2one(
        'school.student', string='Student', required=True, readonly=True,
        ondelete='cascade',
    )
    available_enrollment_ids = fields.Many2many(
        'enroll.enrollment', string='Available Completed Years',
        compute='_compute_available_enrollment_ids',
    )
    enrollment_id = fields.Many2one(
        'enroll.enrollment', string='Completed Academic Year',
        domain="[('id', 'in', available_enrollment_ids)]",
    )
    certificate_period = fields.Char(
        string='Certificate Period', compute='_compute_certificate_period',
    )

    @api.depends('school_student_id', 'school_student_id.certificate_available')
    def _compute_available_enrollment_ids(self):
        for wizard in self:
            wizard.available_enrollment_ids = (
                wizard.school_student_id._get_eligible_certificate_enrollments()
                if wizard.school_student_id else self.env['enroll.enrollment']
            )

    @api.depends('enrollment_id', 'enrollment_id.major_id', 'enrollment_id.term_id')
    def _compute_certificate_period(self):
        for wizard in self:
            enrollment = wizard.enrollment_id
            if enrollment and enrollment.term_id:
                term = enrollment.term_id
                year_label = dict(term._fields['year_level'].selection).get(
                    term.year_level, term.year_level
                )
                wizard.certificate_period = '%s — %s (%s)' % (
                    enrollment.major_id.display_name or enrollment.major_id.name,
                    year_label,
                    term.academic_year,
                )
            else:
                wizard.certificate_period = False

    @api.model
    def _check_student_access(self, student):
        if not student:
            raise AccessError(_('A student profile is required.'))
        user = self.env.user
        if user.has_group('base.group_system') or user.has_group('school_system.group_school_admin'):
            return True
        if not user.has_group('school_system.group_school_student') or student.user_id != user:
            raise AccessError(_('You may only print a certificate for your own student profile.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            student = self.env['school.student'].browse(vals.get('school_student_id')).exists()
            self._check_student_access(student)
            enrollment_id = vals.get('enrollment_id')
            if enrollment_id:
                eligible = student._get_eligible_certificate_enrollments()
                if int(enrollment_id) not in eligible.ids:
                    raise AccessError(_('The selected academic year is not eligible for a certificate.'))
        return super().create(vals_list)

    def write(self, vals):
        for wizard in self:
            student = self.env['school.student'].browse(
                vals.get('school_student_id', wizard.school_student_id.id)
            ).exists()
            self._check_student_access(student)
            enrollment_id = vals.get('enrollment_id', wizard.enrollment_id.id)
            if enrollment_id:
                eligible = student._get_eligible_certificate_enrollments()
                if int(enrollment_id) not in eligible.ids:
                    raise AccessError(_('The selected academic year is not eligible for a certificate.'))
        return super().write(vals)

    def action_print_certificate(self):
        self.ensure_one()
        self._check_student_access(self.school_student_id)
        if not self.enrollment_id:
            raise UserError(_('Select the academic year certificate you want to print.'))
        eligible = self.school_student_id._get_eligible_certificate_enrollments()
        if self.enrollment_id not in eligible:
            raise AccessError(_('The selected academic year is no longer eligible for a certificate.'))
        # Rebuild the results immediately before printing; this also verifies
        # every curriculum subject is finalized and passed.
        self.school_student_id._get_year_certificate_data(self.enrollment_id)
        report = self.env.ref('enroll_system.action_report_student_year_certificate')
        return report.report_action(self)
