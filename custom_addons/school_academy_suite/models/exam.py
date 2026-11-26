from datetime import datetime, timedelta

from odoo import api, fields, models, _, Command
from odoo.exceptions import AccessError, UserError, ValidationError


class SchoolExam(models.Model):
    _name = 'school.exam'
    _description = 'School Examination'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'exam_date, start_time, id desc'

    name = fields.Char(required=True, tracking=True)
    subject_id = fields.Many2one('enroll.subject', required=True, ondelete='restrict', index=True, tracking=True)
    classroom_id = fields.Many2one('school.classroom', required=True, ondelete='restrict', index=True, tracking=True)
    shift = fields.Selection([
        ('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night'),
    ], required=True, tracking=True)
    teacher_id = fields.Many2one('school.teacher', required=True, ondelete='restrict', index=True, tracking=True,
        default=lambda self: self.env['school.teacher'].search([('user_id', '=', self.env.uid)], limit=1))
    exam_date = fields.Date(required=True, index=True, tracking=True)
    start_time = fields.Float(string='Start Time', default=8.0, required=True)
    end_time = fields.Float(string='End Time', default=10.0, required=True)
    duration_hours = fields.Float(compute='_compute_duration', string='Duration', store=True)
    total_marks = fields.Float(default=100.0, required=True)
    instructions = fields.Html(sanitize=True)
    survey_id = fields.Many2one('survey.survey', string='Online Survey / Quiz', ondelete='set null')
    result_ids = fields.One2many('school.exam.result', 'exam_id', string='Student Results')
    result_count = fields.Integer(compute='_compute_result_count')
    completed_count = fields.Integer(compute='_compute_result_count')
    state = fields.Selection([
        ('draft', 'Draft'), ('published', 'Published'),
        ('done', 'Completed'), ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True, index=True)
    calendar_event_id = fields.Many2one('custom.calendar.event', readonly=True, copy=False, ondelete='set null')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.depends('start_time', 'end_time')
    def _compute_duration(self):
        for exam in self:
            exam.duration_hours = max(0.0, exam.end_time - exam.start_time)

    @api.depends('result_ids', 'result_ids.state')
    def _compute_result_count(self):
        for exam in self:
            exam.result_count = len(exam.result_ids)
            exam.completed_count = len(exam.result_ids.filtered(lambda result: result.state == 'graded'))

    @api.constrains('exam_date', 'start_time', 'end_time', 'total_marks')
    def _check_exam_time_and_marks(self):
        for exam in self:
            if exam.start_time < 0 or exam.end_time > 24 or exam.end_time <= exam.start_time:
                raise ValidationError(_('Exam end time must be later than start time and within one day.'))
            if exam.total_marks <= 0:
                raise ValidationError(_('Total marks must be greater than zero.'))
            if exam.exam_date and self.env['custom.calendar.event'].sudo()._is_school_holiday(exam.exam_date):
                raise ValidationError(_('Examinations cannot be scheduled on a public holiday.'))

    def _is_school_admin(self):
        return self.env.user.has_group('school_system.group_school_admin') or self.env.user.has_group('base.group_system')

    def _check_teacher_schedule(self):
        for exam in self:
            if exam._is_school_admin():
                continue
            if not self.env.user.has_group('school_system.group_school_teacher') or exam.teacher_id.user_id != self.env.user:
                raise AccessError(_('You can manage only your own examinations.'))
            slot = self.env['enroll.schedule.slot'].sudo().search_count([
                ('teacher_id', '=', exam.teacher_id.id),
                ('subject_id', '=', exam.subject_id.id),
                ('schedule_id.classroom_id', '=', exam.classroom_id.id),
                ('schedule_id.shift', '=', exam.shift),
                ('schedule_id.active', '=', True),
            ])
            if not slot:
                raise ValidationError(_('You can schedule examinations only for subjects in your teaching timetable.'))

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
        if self.env.user.has_group('school_system.group_school_teacher') and not self.env.user.has_group('school_system.group_school_admin'):
            teacher = self.env['school.teacher'].sudo().search([('user_id', '=', self.env.uid)], limit=1)
            if not teacher:
                raise UserError(_('Your teacher account is not linked to a teacher profile.'))
            for vals in vals_list:
                vals['teacher_id'] = teacher.id
        exams = super().create(vals_list)
        exams._check_teacher_schedule()
        return exams

    def write(self, vals):
        if not self._is_school_admin() and self.env.user.has_group('school_system.group_school_teacher'):
            if 'teacher_id' in vals or any(record.teacher_id.user_id != self.env.user for record in self):
                raise AccessError(_('Teachers can edit only examinations assigned to them.'))
        result = super().write(vals)
        if {'subject_id', 'classroom_id', 'shift', 'teacher_id'}.intersection(vals) or vals.get('state') == 'published':
            # Validate the final values, not the old values being replaced.
            self._check_teacher_schedule()
        if vals.get('state') == 'published':
            # A holiday may have been added after this draft exam was created,
            # so explicitly recheck the date when publishing (constraints alone
            # only run when one of their declared fields is changed).
            self._check_exam_time_and_marks()
            for exam in self:
                if not exam._get_eligible_students():
                    raise UserError(_('No active students are enrolled in this subject, class and shift.'))
        if vals.get('state') == 'published':
            Result = self.env['school.exam.result'].sudo()
            for exam in self:
                existing_ids = set(exam.result_ids.mapped('student_id').ids)
                create_values = [
                    {'exam_id': exam.id, 'student_id': student.id}
                    for student in exam._get_eligible_students() if student.id not in existing_ids
                ]
                if create_values:
                    Result.create(create_values)
        if {'exam_date', 'start_time', 'end_time', 'name', 'state', 'classroom_id', 'shift', 'teacher_id'}.intersection(vals):
            self._sync_calendar_event()
        return result

    def unlink(self):
        if not self._is_school_admin():
            if any(exam.state != 'draft' or exam.result_ids for exam in self):
                raise UserError(_('Only draft examinations without results can be deleted by teachers.'))
            if any(exam.teacher_id.user_id != self.env.user for exam in self):
                raise AccessError(_('You can delete only your own examinations.'))
        return super().unlink()

    def action_publish(self):
        self.write({'state': 'published'})
        return True

    def action_mark_done(self):
        self.write({'state': 'done'})
        return True

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def action_open_results(self):
        self.ensure_one()
        self._check_teacher_schedule()
        return {
            'type': 'ir.actions.act_window', 'name': _('Exam Results'),
            'res_model': 'school.exam.result', 'view_mode': 'list,form',
            'domain': [('exam_id', '=', self.id)],
            'context': {'default_exam_id': self.id, 'create': False},
        }

    def action_open_survey(self):
        self.ensure_one()
        if not self.survey_id:
            raise UserError(_('No Odoo Survey is linked to this examination.'))
        if not (self._is_school_admin() or self.teacher_id.user_id == self.env.user):
            raise AccessError(_('Only the examination teacher or a school administrator can configure its linked survey.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('Linked Online Survey'),
            'res_model': 'survey.survey', 'res_id': self.survey_id.id,
            'view_mode': 'form', 'target': 'current',
        }

    def _sync_calendar_event(self):
        Event = self.env['custom.calendar.event'].sudo()
        for exam in self:
            if exam.state not in ('published', 'done') or not exam.exam_date:
                if exam.calendar_event_id:
                    exam.calendar_event_id.sudo().write({'active': False})
                continue
            start_hour = int(exam.start_time)
            start_minute = round((exam.start_time - start_hour) * 60)
            end_hour = int(exam.end_time)
            end_minute = round((exam.end_time - end_hour) * 60)
            base_date = fields.Date.to_date(exam.exam_date)
            start = datetime.combine(base_date, datetime.min.time()).replace(hour=start_hour, minute=start_minute)
            stop = datetime.combine(base_date, datetime.min.time()).replace(hour=end_hour, minute=end_minute)
            students = exam._get_eligible_students()
            values = {
                'name': _('Examination: %s') % exam.name,
                'start_date': fields.Datetime.to_string(start),
                'stop_date': fields.Datetime.to_string(stop),
                'all_day': False, 'category': 'school', 'school_event_type': 'exam',
                'audience': 'selected', 'school_student_ids': [Command.set(students.ids)],
                'school_teacher_ids': [Command.set(exam.teacher_id.ids)],
                'classroom_ids': [Command.set(exam.classroom_id.ids)],
                'exam_id': exam.id, 'active': exam.state == 'published',
                'description': exam.instructions or exam.name,
            }
            if exam.calendar_event_id:
                exam.calendar_event_id.sudo().write(values)
            else:
                event = Event.create(values)
                super(SchoolExam, exam.sudo()).write({'calendar_event_id': event.id})


class SchoolExamResult(models.Model):
    _name = 'school.exam.result'
    _description = 'Student Examination Result'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'exam_id, student_id'

    exam_id = fields.Many2one('school.exam', required=True, ondelete='cascade', index=True)
    student_id = fields.Many2one('school.student', required=True, ondelete='cascade', index=True)
    teacher_id = fields.Many2one(related='exam_id.teacher_id', store=True, readonly=True)
    subject_id = fields.Many2one(related='exam_id.subject_id', store=True, readonly=True)
    exam_date = fields.Date(related='exam_id.exam_date', store=True, readonly=True)
    total_marks = fields.Float(related='exam_id.total_marks', readonly=True)
    score = fields.Float(tracking=True)
    percentage = fields.Float(compute='_compute_percentage', digits=(5, 2), string='Percentage')
    grade = fields.Selection([
        ('a', 'A'), ('b', 'B'), ('c', 'C'), ('d', 'D'), ('f', 'F'),
    ], compute='_compute_grade', string='Grade')
    feedback = fields.Html(sanitize=True, tracking=True)
    state = fields.Selection([
        ('pending', 'Pending'), ('graded', 'Graded'),
    ], default='pending', required=True, tracking=True, index=True)
    graded_by = fields.Many2one('res.users', readonly=True)
    graded_at = fields.Datetime(readonly=True)

    _unique_exam_student = models.Constraint(
        'unique(exam_id, student_id)',
        'A student can have only one result for an examination.',
    )

    @api.depends('score', 'total_marks')
    def _compute_percentage(self):
        for result in self:
            result.percentage = (result.score / result.total_marks * 100.0) if result.total_marks else 0.0

    @api.depends('percentage')
    def _compute_grade(self):
        for result in self:
            value = result.percentage
            result.grade = 'a' if value >= 85 else 'b' if value >= 70 else 'c' if value >= 55 else 'd' if value >= 50 else 'f'

    def write(self, vals):
        user = self.env.user
        is_admin = user.has_group('school_system.group_school_admin') or user.has_group('base.group_system')
        if user.has_group('school_system.group_school_student') and not is_admin:
            raise AccessError(_('Students cannot edit examination results.'))
        if not is_admin:
            if not user.has_group('school_system.group_school_teacher') or any(record.teacher_id.user_id != user for record in self):
                raise AccessError(_('You can grade only examinations assigned to you.'))
            if {'exam_id', 'student_id', 'state', 'graded_by', 'graded_at'}.intersection(vals):
                raise AccessError(_('Use the grading action to finalize examination results.'))
            if any(record.state == 'graded' for record in self) and {'score', 'feedback'}.intersection(vals):
                raise AccessError(_('A graded examination result is locked. Ask a school administrator to correct it.'))
            if 'score' in vals:
                for record in self:
                    if vals['score'] < 0 or vals['score'] > record.total_marks:
                        raise ValidationError(_('Score must be between zero and the examination total marks.'))
        return super().write(vals)

    def action_grade(self):
        self.ensure_one()
        if not (self.env.user.has_group('school_system.group_school_admin') or self.env.user.has_group('base.group_system') or self.teacher_id.user_id == self.env.user):
            raise AccessError(_('Only the assigned teacher can grade this examination.'))
        if self.score < 0 or self.score > self.total_marks:
            raise ValidationError(_('Score must be between zero and the examination total marks.'))
        super(SchoolExamResult, self).write({
            'state': 'graded', 'graded_by': self.env.user.id, 'graded_at': fields.Datetime.now(),
        })
        return True
