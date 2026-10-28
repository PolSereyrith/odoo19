from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError


class SchoolStudent(models.Model):
    _inherit = 'school.student'

    academic_stage_display = fields.Char(
        string='Academic Stage',
        compute='_compute_current_enrollment_summary',
    )
    enrollment_date = fields.Date(
        string='Enrollment Date',
        compute='_compute_current_enrollment_summary',
    )

    @api.depends(
        'enrollment_history_ids.status',
        'enrollment_history_ids.is_makeup',
        'enrollment_history_ids.enrollment_date',
        'enrollment_history_ids.term_id',
        'enrollment_history_ids.term_id.stage_display',
    )
    def _compute_current_enrollment_summary(self):
        for student in self:
            enrollments = student.enrollment_history_ids.filtered(
                lambda enrollment: (
                    enrollment.term_id
                    and not enrollment.is_makeup
                    and enrollment.status in ('enrolled', 'completed')
                )
            )
            if not enrollments:
                enrollments = student.enrollment_history_ids.filtered(
                    lambda enrollment: (
                        enrollment.term_id
                        and not enrollment.is_makeup
                        and enrollment.status not in ('draft', 'rejected')
                    )
                )
            latest = enrollments.sorted(
                key=lambda enrollment: (
                    enrollment.enrollment_date or date.min,
                    enrollment.id,
                ),
                reverse=True,
            )[:1]
            student.academic_stage_display = latest.term_id.stage_display if latest else False
            student.enrollment_date = latest.enrollment_date if latest else False

    enrollment_history_ids = fields.One2many(
        'enroll.enrollment', 'school_student_id', string='Class Enrollments',
    )
    failed_subject_count = fields.Integer(
        string='Failed Subjects', compute='_compute_failed_subject_count',
    )

    @api.depends(
        'score_ids.subject_score_ids.score',
        'score_ids.subject_score_ids.is_graded',
        'score_ids.subject_score_ids.subject_id.term_name',
        'score_ids.subject_score_ids.subject_id.enrollment_id.term_id.start_date',
    )
    def _compute_failed_subject_count(self):
        for student in self:
            student.failed_subject_count = len(student._get_unresolved_failed_lines())

    def _get_unresolved_failed_lines(self):
        """Return the latest finalized attempt for each subject when it is still below 50."""
        self.ensure_one()
        lines = self.score_line_ids.filtered(lambda line: line.is_graded)
        latest_by_subject = {}
        Term = self.env['enroll.term']
        for line in lines:
            key = line.subject_code or line.subject_name or str(line.subject_id.id)
            subject_snapshot = line.subject_id
            term = (
                subject_snapshot.enrollment_id.term_id
                if subject_snapshot and subject_snapshot.enrollment_id
                else False
            )
            if not term and subject_snapshot and subject_snapshot.term_name:
                term = Term.search([('name', '=', subject_snapshot.term_name)], limit=1)
            term_date = term.start_date if term and term.start_date else date.min
            attempt_order = (term_date, line.id)
            previous = latest_by_subject.get(key)
            if not previous or attempt_order > previous[0]:
                latest_by_subject[key] = (attempt_order, line)

        unresolved_ids = [
            line.id
            for _order, line in latest_by_subject.values()
            if line.score < 50
        ]
        return self.env['school.student.score.line'].browse(unresolved_ids)

    def action_create_makeup_enrollment(self):
        self.ensure_one()
        if not self.enrollment_student_id:
            raise UserError(
                'This school record is not linked to an Enrollment System student.'
            )
        enrollment_student = self.env['enroll.student'].browse(
            self.enrollment_student_id
        ).exists()
        if not enrollment_student:
            raise UserError('The linked enrollment student could not be found.')

        failed_lines = self._get_unresolved_failed_lines()
        if not failed_lines:
            raise UserError('This student has no finalized subjects below 50%.')

        context = {
            'default_student_id': enrollment_student.id,
            'default_is_makeup': True,
        }
        if len(failed_lines) == 1:
            context['default_failed_subject_line_id'] = failed_lines.id

        return {
            'type': 'ir.actions.act_window',
            'name': 'Makeup Subject Enrollment',
            'res_model': 'enroll.enrollment',
            'view_mode': 'form',
            'target': 'current',
            'context': context,
        }


class SchoolStudentSubject(models.Model):
    _inherit = 'school.student.subject'

    enroll_subject_id = fields.Many2one(
        'enroll.subject', string='Source Subject', ondelete='set null',
    )
    class_id = fields.Many2one('school.classroom', string='Class', ondelete='set null')
    shift = fields.Selection(
        [('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night')],
        string='Shift',
    )
    enrollment_id = fields.Many2one(
        'enroll.enrollment', string='Enrollment', ondelete='set null',
    )
