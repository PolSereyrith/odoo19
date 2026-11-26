from datetime import timedelta

from odoo import api, fields, models, _, Command
from odoo.exceptions import AccessError, UserError, ValidationError


class SchoolAssignment(models.Model):
    _name = 'school.assignment'
    _description = 'School Assignment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'due_date, id desc'

    name = fields.Char(required=True, tracking=True)
    assignment_type = fields.Selection([
        ('homework', 'Homework'), ('project', 'Project'),
        ('lab', 'Lab Work'), ('reading', 'Reading'), ('other', 'Other'),
    ], default='homework', required=True, tracking=True)
    subject_id = fields.Many2one('enroll.subject', required=True, ondelete='restrict', index=True, tracking=True)
    classroom_id = fields.Many2one('school.classroom', required=True, ondelete='restrict', index=True, tracking=True)
    shift = fields.Selection([
        ('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night'),
    ], required=True, tracking=True)
    teacher_id = fields.Many2one('school.teacher', required=True, ondelete='restrict', index=True, tracking=True,
        default=lambda self: self.env['school.teacher'].search([('user_id', '=', self.env.uid)], limit=1))
    issue_date = fields.Date(default=fields.Date.context_today, required=True)
    due_date = fields.Date(required=True, index=True)
    max_score = fields.Float(string='Maximum Score', default=100.0, required=True)
    description = fields.Html(string='Instructions', sanitize=True)
    attachment_ids = fields.Many2many(
        'ir.attachment', 'school_assignment_attachment_rel', 'assignment_id', 'attachment_id',
        string='Reference Files',
    )
    submission_ids = fields.One2many('school.assignment.submission', 'assignment_id', string='Submissions')
    submission_count = fields.Integer(compute='_compute_counts')
    submitted_count = fields.Integer(compute='_compute_counts')
    eligible_student_count = fields.Integer(compute='_compute_counts')
    state = fields.Selection([
        ('draft', 'Draft'), ('published', 'Published'),
        ('closed', 'Closed'), ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True, index=True)
    calendar_event_id = fields.Many2one('custom.calendar.event', readonly=True, copy=False, ondelete='set null')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.depends('submission_ids', 'submission_ids.state', 'classroom_id', 'subject_id', 'shift')
    def _compute_counts(self):
        for assignment in self:
            assignment.submission_count = len(assignment.submission_ids)
            assignment.submitted_count = len(assignment.submission_ids.filtered(lambda item: item.state in ('submitted', 'graded', 'late')))
            assignment.eligible_student_count = len(assignment._get_eligible_students())

    @api.constrains('issue_date', 'due_date', 'max_score')
    def _check_assignment_dates_and_score(self):
        for assignment in self:
            if assignment.issue_date and assignment.due_date and assignment.due_date < assignment.issue_date:
                raise ValidationError(_('The due date cannot be earlier than the issue date.'))
            if assignment.max_score <= 0:
                raise ValidationError(_('Maximum score must be greater than zero.'))

    def _is_school_admin(self):
        return self.env.user.has_group('school_system.group_school_admin') or self.env.user.has_group('base.group_system')

    def _check_teacher_schedule(self, allow_admin=True):
        for assignment in self:
            if allow_admin and assignment._is_school_admin():
                continue
            if not self.env.user.has_group('school_system.group_school_teacher') or assignment.teacher_id.user_id != self.env.user:
                raise AccessError(_('You can manage only your own teaching assignments.'))
            slot = self.env['enroll.schedule.slot'].sudo().search_count([
                ('teacher_id', '=', assignment.teacher_id.id),
                ('subject_id', '=', assignment.subject_id.id),
                ('schedule_id.classroom_id', '=', assignment.classroom_id.id),
                ('schedule_id.shift', '=', assignment.shift),
                ('schedule_id.active', '=', True),
            ])
            if not slot:
                raise ValidationError(_('You can assign work only to a subject, class and shift in your teaching timetable.'))

    def _get_eligible_students(self):
        self.ensure_one()
        snapshots = self.env['school.student.subject'].sudo().search([
            ('active', '=', True), ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
            ('enroll_subject_id', '=', self.subject_id.id),
            ('class_id', '=', self.classroom_id.id), ('shift', '=', self.shift),
        ])
        return snapshots.mapped('student_id')

    @api.model_create_multi
    def create(self, vals_list):
        user = self.env.user
        is_school_admin = (
            user.has_group('school_system.group_school_admin')
            or user.has_group('base.group_system')
        )
        if is_school_admin or not user.has_group('school_system.group_school_teacher'):
            raise AccessError(_('Only teacher accounts can create new assignments. Administrators can review and manage existing assignments.'))

        teacher = self.env['school.teacher'].sudo().search([('user_id', '=', user.id)], limit=1)
        if not teacher:
            raise UserError(_('Your teacher account is not linked to a teacher profile.'))

        # Never trust a teacher_id submitted by the client: assignments always
        # belong to the logged-in teacher profile.
        normalized_vals = []
        for values in vals_list:
            values = dict(values)
            values['teacher_id'] = teacher.id
            normalized_vals.append(values)

        records = super().create(normalized_vals)
        records._check_teacher_schedule(allow_admin=False)
        return records

    def write(self, vals):
        if not self._is_school_admin() and self.env.user.has_group('school_system.group_school_teacher'):
            if 'teacher_id' in vals:
                raise AccessError(_('Teachers cannot reassign an assignment to another teacher.'))
            if any(record.teacher_id.user_id != self.env.user for record in self):
                raise AccessError(_('You can edit only your own assignments.'))
        result = super().write(vals)
        if {'subject_id', 'classroom_id', 'shift', 'teacher_id'}.intersection(vals) or vals.get('state') == 'published':
            # Validate the final values. Checking before super() would validate
            # the old subject/class/shift when a teacher edits the assignment.
            self._check_teacher_schedule()
        if vals.get('state') == 'published':
            for assignment in self:
                if not assignment._get_eligible_students():
                    raise UserError(_('No active students are enrolled in this subject, class and shift.'))
        if {'due_date', 'name', 'state', 'classroom_id', 'shift', 'teacher_id'}.intersection(vals):
            self._sync_calendar_event()
        return result

    def unlink(self):
        if not self._is_school_admin():
            if any(assignment.state != 'draft' or assignment.submission_ids for assignment in self):
                raise UserError(_('Only draft assignments without submissions can be deleted by teachers.'))
            if any(assignment.teacher_id.user_id != self.env.user for assignment in self):
                raise AccessError(_('You can delete only your own assignments.'))
        return super().unlink()

    def action_publish(self):
        self.write({'state': 'published'})
        return True

    def action_close(self):
        self.write({'state': 'closed'})
        return True

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def action_open_submissions(self):
        self.ensure_one()
        self._check_teacher_schedule()
        return {
            'type': 'ir.actions.act_window', 'name': _('Submissions'),
            'res_model': 'school.assignment.submission', 'view_mode': 'list,form',
            'domain': [('assignment_id', '=', self.id)],
            'context': {'default_assignment_id': self.id, 'create': False},
        }

    def action_open_my_submission(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only students can open their submission.'))
        if self.state not in ('published', 'closed'):
            raise UserError(_('This assignment is not available to students.'))
        student = self.env['school.student'].sudo().search([('user_id', '=', self.env.uid)], limit=1)
        if not student or student not in self._get_eligible_students():
            raise AccessError(_('This assignment is not assigned to your enrolled class.'))
        submission = self.env['school.assignment.submission'].search([
            ('assignment_id', '=', self.id), ('student_id', '=', student.id),
        ], limit=1)
        if not submission and self.state == 'closed':
            raise UserError(_('This assignment is closed. You can review an existing submission, but cannot start a new one.'))
        if not submission:
            submission = self.env['school.assignment.submission'].create({
                'assignment_id': self.id, 'student_id': student.id,
            })
        return {
            'type': 'ir.actions.act_window', 'name': _('My Submission'),
            'res_model': 'school.assignment.submission', 'res_id': submission.id,
            'view_mode': 'form', 'target': 'current',
            'context': {'form_view_initial_mode': 'edit' if self.state == 'published' else 'view'},
        }

    def _sync_calendar_event(self):
        Event = self.env['custom.calendar.event'].sudo()
        for assignment in self:
            if assignment.state not in ('published', 'closed') or not assignment.due_date:
                if assignment.calendar_event_id:
                    assignment.calendar_event_id.sudo().write({'active': False})
                continue
            start = fields.Datetime.to_datetime(assignment.due_date)
            stop = start + timedelta(days=1)
            students = assignment._get_eligible_students()
            values = {
                'name': _('Assignment Due: %s') % assignment.name,
                'start_date': fields.Datetime.to_string(start),
                'stop_date': fields.Datetime.to_string(stop),
                'all_day': True, 'category': 'school', 'school_event_type': 'assignment',
                'audience': 'selected', 'school_student_ids': [Command.set(students.ids)],
                'school_teacher_ids': [Command.set(assignment.teacher_id.ids)],
                'classroom_ids': [Command.set(assignment.classroom_id.ids)],
                'assignment_id': assignment.id, 'active': assignment.state == 'published',
                'description': assignment.description or assignment.name,
            }
            if assignment.calendar_event_id:
                assignment.calendar_event_id.sudo().write(values)
            else:
                event = Event.create(values)
                super(SchoolAssignment, assignment.sudo()).write({'calendar_event_id': event.id})


class SchoolAssignmentSubmission(models.Model):
    _name = 'school.assignment.submission'
    _description = 'Student Assignment Submission'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'submitted_at desc, id desc'

    assignment_id = fields.Many2one('school.assignment', required=True, ondelete='cascade', index=True)
    student_id = fields.Many2one('school.student', required=True, ondelete='cascade', index=True)
    submitted_at = fields.Datetime(readonly=True, copy=False, tracking=True)
    submission_text = fields.Html(string='Student Response', sanitize=True)
    attachment_ids = fields.Many2many(
        'ir.attachment', 'school_assignment_submission_attachment_rel',
        'submission_id', 'attachment_id', string='Submitted Files',
    )
    state = fields.Selection([
        ('draft', 'Draft'), ('submitted', 'Submitted'), ('late', 'Late'), ('graded', 'Graded'),
    ], default='draft', required=True, tracking=True, index=True)
    score = fields.Float(string='Score', tracking=True)
    feedback = fields.Html(string='Teacher Feedback', sanitize=True, tracking=True)
    graded_by = fields.Many2one('res.users', readonly=True)
    graded_at = fields.Datetime(readonly=True)
    max_score = fields.Float(related='assignment_id.max_score', readonly=True)
    teacher_id = fields.Many2one(related='assignment_id.teacher_id', store=True, readonly=True)
    due_date = fields.Date(related='assignment_id.due_date', readonly=True)

    _unique_assignment_student = models.Constraint(
        'unique(assignment_id, student_id)',
        'A student can submit only one record for each assignment.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        user = self.env.user
        is_admin = user.has_group('school_system.group_school_admin') or user.has_group('base.group_system')
        if user.has_group('school_system.group_school_student') and not is_admin:
            student = self.env['school.student'].sudo().search([('user_id', '=', user.id)], limit=1)
            if not student:
                raise AccessError(_('Your login is not linked to a student profile.'))
            for vals in vals_list:
                if vals.get('student_id') not in (False, student.id):
                    raise AccessError(_('You can create submissions only for your own student profile.'))
                assignment = self.env['school.assignment'].sudo().browse(vals.get('assignment_id')).exists()
                if not assignment or assignment.state != 'published' or student not in assignment._get_eligible_students():
                    raise AccessError(_('You can submit only to published assignments assigned to your class and subject.'))
                vals.update({
                    'student_id': student.id,
                    'state': 'draft',
                    'submitted_at': False,
                    'score': 0.0,
                    'feedback': False,
                    'graded_by': False,
                    'graded_at': False,
                })
        return super().create(vals_list)

    def write(self, vals):
        user = self.env.user
        is_admin = user.has_group('school_system.group_school_admin') or user.has_group('base.group_system')
        if user.has_group('school_system.group_school_student') and not is_admin:
            if any(record.student_id.user_id != user for record in self):
                raise AccessError(_('You can edit only your own submission.'))
            protected = {'score', 'feedback', 'graded_by', 'graded_at', 'state', 'student_id', 'assignment_id', 'submitted_at'}
            if protected.intersection(vals):
                raise AccessError(_('Students cannot change submission grading or ownership fields.'))
            if any(record.assignment_id.state != 'published' for record in self):
                raise UserError(_('This assignment is closed. Contact your teacher if you need a correction.'))
            if any(record.state != 'draft' for record in self):
                raise UserError(_('A submitted assignment can no longer be edited. Contact your teacher for changes.'))
        elif user.has_group('school_system.group_school_teacher') and not is_admin:
            if any(record.teacher_id.user_id != user for record in self):
                raise AccessError(_('Teachers can assess only submissions for their own assignments.'))
            if {'assignment_id', 'student_id', 'submission_text', 'attachment_ids', 'submitted_at', 'state', 'graded_by', 'graded_at'}.intersection(vals):
                raise AccessError(_('Use the submission and grading actions to change workflow or ownership fields.'))
            if any(record.state == 'graded' for record in self) and {'score', 'feedback'}.intersection(vals):
                raise AccessError(_('A graded submission is locked. Ask a school administrator to reopen or correct it.'))
            if {'score', 'feedback'}.intersection(vals) and any(record.state not in ('submitted', 'late') for record in self):
                raise AccessError(_('Teachers can assess a submission only after the student submits it.'))
            if 'score' in vals:
                for record in self:
                    if vals['score'] < 0 or vals['score'] > record.max_score:
                        raise ValidationError(_('Score must be between zero and the assignment maximum score.'))
        return super().write(vals)

    def action_submit(self):
        self.ensure_one()
        if self.student_id.user_id != self.env.user:
            raise AccessError(_('You can submit only your own work.'))
        if self.assignment_id.state != 'published':
            raise UserError(_('This assignment is closed or unavailable for submissions.'))
        if self.state != 'draft':
            raise UserError(_('This submission has already been submitted.'))
        now = fields.Datetime.now()
        state = 'late' if self.assignment_id.due_date and fields.Date.to_date(now) > self.assignment_id.due_date else 'submitted'
        super(SchoolAssignmentSubmission, self).write({'submitted_at': now, 'state': state})
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': _('Submission received'), 'message': _('Your work has been submitted.'), 'type': 'success',
        }}

    def action_grade(self):
        self.ensure_one()
        if not (self.env.user.has_group('school_system.group_school_admin') or self.env.user.has_group('base.group_system') or self.teacher_id.user_id == self.env.user):
            raise AccessError(_('Only the assigned teacher can grade this submission.'))
        if self.state not in ('submitted', 'late'):
            raise UserError(_('Only submitted or late work can be graded.'))
        if self.score < 0 or self.score > self.max_score:
            raise ValidationError(_('Score must be between 0 and the assignment maximum score.'))
        super(SchoolAssignmentSubmission, self).write({
            'state': 'graded', 'graded_by': self.env.user.id, 'graded_at': fields.Datetime.now(),
        })
        return True
