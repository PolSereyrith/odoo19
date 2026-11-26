from datetime import datetime, time, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class SchoolLeaveRequest(models.Model):
    _name = 'school.leave.request'
    _description = 'Student Leave Permission Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'
    _rec_name = 'name'

    name = fields.Char(
        string='Permission Reference', required=True, readonly=True,
        copy=False, default='New', tracking=True, index=True,
    )
    student_id = fields.Many2one(
        'school.student', string='Student', required=True, readonly=True,
        index=True, ondelete='restrict', tracking=True,
    )
    student_code = fields.Char(related='student_id.student_id', string='Student ID', readonly=True)
    classroom_id = fields.Many2one(
        'school.classroom', related='student_id.class_id', string='Class',
        store=True, readonly=True,
    )
    teacher_id = fields.Many2one(
        'school.teacher', string='Reviewing Teacher', index=True,
        ondelete='restrict', tracking=True,
        help='The class/advisory teacher who reviews this student request.',
    )
    responsible_teacher_ids = fields.Many2many(
        'school.teacher',
        'school_leave_request_responsible_teacher_rel',
        'request_id', 'teacher_id',
        string='Teachers Responsible on Requested Dates',
        readonly=True, copy=False,
        help='Teachers who have at least one timetable period with this student '
             'on one of the requested school days.',
    )
    request_type = fields.Selection([
        ('absence', 'Leave of Absence'),
        ('sick', 'Sick Leave'),
        ('family', 'Family / Emergency Affair'),
        ('official', 'School Activity / Official Duty'),
        ('late_early', 'Late Arrival / Early Departure'),
        ('other', 'Other Reason'),
    ], string='Permission Type', required=True, default='absence', tracking=True)
    time_period = fields.Selection([
        ('full_day', 'Full Day(s)'),
        ('morning', 'Morning Only'),
        ('afternoon', 'Afternoon Only'),
        ('custom', 'Specific Hours'),
    ], string='Time Period', required=True, default='full_day', tracking=True)
    date_from = fields.Date(string='Start Date', required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date(string='End Date', required=True, default=fields.Date.context_today, tracking=True)
    time_from = fields.Float(string='Time From')
    time_to = fields.Float(string='Time To')
    duration_days = fields.Float(
        string='Duration (Days)', compute='_compute_duration_days', store=True,
        digits=(16, 2),
    )
    reason = fields.Text(string='Reason & Explanation', required=True, tracking=True)
    attachment_ids = fields.Many2many(
        'ir.attachment', 'school_leave_request_attachment_rel',
        'request_id', 'attachment_id', string='Supporting Documents',
    )
    teacher_note = fields.Text(string='Teacher Decision Note', tracking=True)
    refusal_reason = fields.Text(string='Reason for Not Approving')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Pending Approval'),
        ('approved', 'Approved'),
        ('refused', 'Not Approved'),
        ('cancelled', 'Cancelled'),
    ], string='Status', required=True, default='draft', tracking=True, index=True)
    submitted_at = fields.Datetime(string='Submitted On', readonly=True)
    decision_date = fields.Datetime(string='Decision Date', readonly=True)
    decision_by = fields.Many2one('res.users', string='Decision By', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company, index=True,
    )

    _date_range_constraint = models.Constraint(
        'CHECK(date_to >= date_from)',
        'The end date must be on or after the start date.',
    )

    def init(self):
        """Rebuild teacher visibility for pending/historical requests on upgrade.

        This keeps existing submitted requests from disappearing from teachers'
        queues when the new timetable-scoped record rule is installed.
        """
        existing = self.sudo().search([('state', 'in', ['submitted', 'approved', 'refused'])])
        if existing:
            existing._refresh_scheduled_teachers()

    @api.depends('date_from', 'date_to', 'time_period', 'time_from', 'time_to')
    def _compute_duration_days(self):
        for request in self:
            if not request.date_from or not request.date_to or request.date_to < request.date_from:
                request.duration_days = 0.0
                continue
            total_days = (request.date_to - request.date_from).days + 1
            if request.time_period in ('morning', 'afternoon'):
                request.duration_days = 0.5 * total_days
            elif request.time_period == 'custom' and total_days == 1:
                request.duration_days = max(0.0, min(1.0, (request.time_to - request.time_from) / 8.0))
            else:
                request.duration_days = float(total_days)

    @api.model
    def _is_school_admin(self):
        return (
            self.env.su
            or self.env.user.has_group('base.group_system')
            or self.env.user.has_group('school_system.group_school_admin')
        )

    @api.model
    def _current_student(self):
        students = self.env['school.student'].sudo().search([
            ('user_id', '=', self.env.uid),
        ], limit=2)
        if not students:
            raise UserError(_('No student profile is linked to your login. Please contact the school administrator.'))
        if len(students) > 1:
            raise AccessError(_('More than one student profile is linked to your login. Please contact the school administrator.'))
        return students

    @api.model
    def _teacher_has_reviewer_login(self, teacher):
        """Return whether a teacher profile is connected to a usable Teacher login.

        Older school data can have a teacher email and profile but no user_id.
        When exactly one active Teacher login matches that email, link it safely.
        """
        teacher = teacher.sudo().exists()
        if not teacher or not teacher.active:
            return False

        user = teacher.user_id
        if not user and teacher.email:
            candidates = self.env['res.users'].sudo().search([
                ('active', '=', True),
                '|',
                ('login', '=ilike', teacher.email.strip()),
                ('partner_id.email', '=ilike', teacher.email.strip()),
            ])
            candidates = candidates.filtered(
                lambda candidate: candidate.has_group('school_system.group_school_teacher')
            )
            if len(candidates) == 1:
                already_linked = self.env['school.teacher'].sudo().search([
                    ('user_id', '=', candidates.id),
                    ('id', '!=', teacher.id),
                ], limit=1)
                if not already_linked:
                    teacher.write({'user_id': candidates.id})
                    user = candidates

        return bool(
            user
            and user.active
            and user.has_group('school_system.group_school_teacher')
        )

    @api.model
    def _get_scheduled_teachers(self, student, date_from, date_to,
                                time_period='full_day', time_from=0.0, time_to=0.0):
        """Find only teachers with an actual timetable period for this student
        on at least one requested date.

        For multi-day requests, a teacher is included only when they teach the
        student's enrolled class/shift on one of the dates in the interval.
        Make-up subject snapshots are respected as separate class/shift groups.
        Cambodian public holidays and weekends are excluded because no lessons
        are scheduled on those dates.
        """
        student = student.sudo().exists()
        if not student or not date_from or not date_to or date_to < date_from:
            return self.env['school.teacher'].sudo().browse()

        start = fields.Date.to_date(date_from)
        end = fields.Date.to_date(date_to)
        if not start or not end or end < start:
            return self.env['school.teacher'].sudo().browse()

        # Build the exact class/shift/subject scope the student is registered in.
        # The normal class/shift is used only as a compatibility fallback when
        # older student records have no subject snapshots at all.
        groups = {}
        snapshots = student.subject_ids.filtered(
            lambda item: item.active
            and item.enroll_subject_id
            and (not item.enrollment_id or item.enrollment_id.status in ('approved', 'enrolled'))
        )
        for snapshot in snapshots:
            classroom = snapshot.class_id or (student.class_id if not snapshot.is_makeup else False)
            shift = snapshot.shift or (student.shift if not snapshot.is_makeup else False)
            if not classroom or not shift:
                continue
            key = (classroom.id, shift)
            groups.setdefault(key, set()).add(snapshot.enroll_subject_id.id)

        if not groups and student.class_id and student.shift:
            groups[(student.class_id.id, student.shift)] = None

        if not groups:
            return self.env['school.teacher'].sudo().browse()

        weekday_keys = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday')
        weekdays_in_range = set()
        current = start
        while current <= end:
            if current.weekday() < 5:
                weekdays_in_range.add(weekday_keys[current.weekday()])
            current += timedelta(days=1)
        if not weekdays_in_range:
            return self.env['school.teacher'].sudo().browse()

        # Exclude Cambodian public holidays from reviewer routing.
        holiday_dates = set()
        if 'custom.calendar.event' in self.env.registry.models:
            range_start = datetime.combine(start, time.min)
            range_stop = datetime.combine(end + timedelta(days=1), time.min)
            holidays = self.env['custom.calendar.event'].sudo().search([
                ('active', '=', True),
                ('is_public_holiday', '=', True),
                ('start_date', '<', fields.Datetime.to_string(range_stop)),
                ('stop_date', '>', fields.Datetime.to_string(range_start)),
            ])
            for holiday in holidays:
                holiday_start_dt = fields.Datetime.to_datetime(holiday.start_date)
                holiday_stop_dt = fields.Datetime.to_datetime(holiday.stop_date)
                holiday_start = holiday_start_dt.date()
                # stop_date is an exclusive boundary in Odoo calendar events.
                # Subtract a microsecond so an all-day holiday ending at midnight
                # does not also exclude the following school day.
                holiday_last_day = (holiday_stop_dt - timedelta(microseconds=1)).date()
                day = max(start, holiday_start)
                last_day = min(end, holiday_last_day)
                while day <= last_day:
                    holiday_dates.add(day)
                    day += timedelta(days=1)

        scheduled_days = set()
        current = start
        while current <= end:
            if current.weekday() < 5 and current not in holiday_dates:
                scheduled_days.add(weekday_keys[current.weekday()])
            current += timedelta(days=1)
        if not scheduled_days:
            return self.env['school.teacher'].sudo().browse()

        class_ids = sorted({class_id for class_id, _shift in groups})
        shift_values = sorted({shift for _class_id, shift in groups})
        slots = self.env['enroll.schedule.slot'].sudo().search([
            ('day', 'in', sorted(scheduled_days)),
            ('schedule_id.active', '=', True),
            ('schedule_id.classroom_id.active', '=', True),
            ('schedule_id.classroom_id', 'in', class_ids),
            ('schedule_id.shift', 'in', shift_values),
            ('subject_id', '!=', False),
            ('subject_id.active', '=', True),
            ('teacher_id', '!=', False),
        ])

        def overlaps_requested_period(slot):
            if time_period == 'morning':
                return slot.start_time < 12.0 and slot.end_time > 0.0
            if time_period == 'afternoon':
                return slot.start_time < 18.0 and slot.end_time > 12.0
            if time_period == 'custom':
                return slot.start_time < time_to and slot.end_time > time_from
            return True

        Teacher = self.env['school.teacher'].sudo()
        teacher_ids = set()
        for slot in slots:
            schedule = slot.schedule_id
            group_key = (schedule.classroom_id.id, schedule.shift)
            if group_key not in groups:
                continue
            subject_ids = groups[group_key]
            if subject_ids is not None and slot.subject_id.id not in subject_ids:
                continue
            if not overlaps_requested_period(slot):
                continue
            teacher = slot.teacher_id.exists()
            if teacher and self._teacher_has_reviewer_login(teacher):
                teacher_ids.add(teacher.id)

        return Teacher.browse(sorted(teacher_ids))

    def _refresh_scheduled_teachers(self):
        """Persist the teachers who actually teach this student during the
        requested date/time range. Also keep the legacy single reviewer field
        pointing at one of those teachers for display and admin convenience.
        """
        for request in self.sudo():
            teachers = request._get_scheduled_teachers(
                request.student_id,
                request.date_from,
                request.date_to,
                request.time_period,
                request.time_from,
                request.time_to,
            )
            reviewer = request.teacher_id if request.teacher_id in teachers else teachers[:1]
            request.write({
                'responsible_teacher_ids': [(6, 0, teachers.ids)],
                'teacher_id': reviewer.id if reviewer else False,
            })
        return True

    def _is_current_user_responsible_teacher(self):
        user_id = self.env.uid
        return any(
            teacher.user_id.id == user_id
            for request in self
            for teacher in request.responsible_teacher_ids
        )

    @api.model
    def default_get(self, fields_list):
        """Pre-fill the readonly requester fields when a student opens New.

        create() is too late for required readonly fields: the web client validates
        the unsaved form before it calls create().
        """
        defaults = super().default_get(fields_list)
        is_student = self.env.user.has_group('school_system.group_school_student')
        if is_student and not self._is_school_admin() and 'student_id' in fields_list:
            student = self._current_student()
            defaults['student_id'] = student.id
            if 'teacher_id' in fields_list:
                # Reviewer(s) are resolved from the actual requested dates after
                # the draft is saved; never assign a generic class/subject teacher.
                defaults['teacher_id'] = False
            if 'company_id' in fields_list and not defaults.get('company_id'):
                defaults['company_id'] = self.env.company.id
        return defaults

    @api.model_create_multi
    def create(self, vals_list):
        is_admin = self._is_school_admin()
        is_student = self.env.user.has_group('school_system.group_school_student')
        if not is_admin and not is_student:
            raise AccessError(_('Only students can create leave permission requests.'))

        current_student = self._current_student() if is_student and not is_admin else False
        for index, original_vals in enumerate(vals_list):
            vals = dict(original_vals)
            if is_student and not is_admin:
                allowed_create_fields = {
                    'request_type', 'time_period', 'date_from', 'date_to',
                    'time_from', 'time_to', 'reason', 'attachment_ids',
                }
                vals = {key: value for key, value in vals.items() if key in allowed_create_fields}
                vals.update({
                    'student_id': current_student.id,
                    'teacher_id': False,
                    'responsible_teacher_ids': [(5, 0, 0)],
                    'state': 'draft',
                    'company_id': self.env.company.id,
                })
            if not vals.get('name') or vals.get('name') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('school.leave.request') or 'LR/NEW'
            vals_list[index] = vals

        requests = super().create(vals_list)
        requests.sudo()._refresh_scheduled_teachers()
        return requests

    def write(self, vals):
        refresh_fields = {
            'student_id', 'date_from', 'date_to', 'time_period',
            'time_from', 'time_to',
        }
        if self._is_school_admin():
            result = super().write(vals)
            if refresh_fields.intersection(vals):
                self.sudo()._refresh_scheduled_teachers()
            return result

        user = self.env.user
        if user.has_group('school_system.group_school_student'):
            allowed = {
                'request_type', 'time_period', 'date_from', 'date_to',
                'time_from', 'time_to', 'reason', 'attachment_ids',
            }
            if set(vals) - allowed:
                raise AccessError(_('Students can only edit the details of their own draft leave requests.'))
            if any(req.student_id.user_id.id != user.id or req.state != 'draft' for req in self):
                raise AccessError(_('Only your own draft leave requests can be edited.'))
            result = super().write(vals)
            if refresh_fields.intersection(vals):
                self.sudo()._refresh_scheduled_teachers()
            return result

        if user.has_group('school_system.group_school_teacher'):
            if set(vals) - {'teacher_note'}:
                raise AccessError(_('Teachers can add a decision note and use the approval buttons; they cannot directly change request status.'))
            if any(
                req.state != 'submitted'
                or user.id not in req.responsible_teacher_ids.mapped('user_id').ids
                for req in self
            ):
                raise AccessError(_('You can only add a note to pending requests for dates when you teach this student.'))
            return super().write(vals)
        raise AccessError(_('You do not have permission to modify leave requests.'))

    def unlink(self):
        if self._is_school_admin():
            return super().unlink()
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only administrators can delete leave requests.'))
        if any(req.student_id.user_id.id != self.env.uid or req.state != 'draft' for req in self):
            raise AccessError(_('Only your own draft leave requests can be deleted.'))
        return super().unlink()

    def _check_student_owner(self):
        if self._is_school_admin():
            return
        if not self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Only the requesting student can perform this action.'))
        if any(req.student_id.user_id.id != self.env.uid for req in self):
            raise AccessError(_('You can only act on your own leave requests.'))

    def _check_reviewer(self):
        if self._is_school_admin():
            return
        if not self.env.user.has_group('school_system.group_school_teacher'):
            raise AccessError(_('Only teachers responsible for the requested schedule dates or school administrators can review leave requests.'))
        if any(self.env.uid not in request.responsible_teacher_ids.mapped('user_id').ids for request in self):
            raise AccessError(_('You can only review requests for dates when you are scheduled to teach this student.'))

    @staticmethod
    def _requested_time_interval(request):
        """Map the request period to a comparable 24-hour interval."""
        if request.time_period == 'morning':
            return (0.0, 12.0)
        if request.time_period == 'afternoon':
            # The timetable's afternoon reviewer window ends at 18:00.
            return (12.0, 18.0)
        if request.time_period == 'custom':
            return (request.time_from or 0.0, request.time_to or 0.0)
        return (0.0, 24.0)

    @api.model
    def _leave_requests_overlap(self, first, second):
        """Check date AND time-period intersection between two requests."""
        overlap_start = max(first.date_from, second.date_from)
        overlap_end = min(first.date_to, second.date_to)
        if overlap_start > overlap_end:
            return False
        first_start, first_end = self._requested_time_interval(first)
        second_start, second_end = self._requested_time_interval(second)
        return max(first_start, second_start) < min(first_end, second_end)

    def action_submit(self):
        for request in self:
            request._check_student_owner()
            if request.state != 'draft':
                raise UserError(_('Only draft leave requests can be submitted.'))
            # Route strictly to teachers who have an actual timetable period
            # with this student on at least one requested school day.
            request.sudo()._refresh_scheduled_teachers()
            responsible_teachers = request.responsible_teacher_ids
            if responsible_teachers:
                reviewer_message = _(
                    'Leave request submitted. It is visible to the teachers scheduled '
                    'to teach this student during the requested date/time range: %s.',
                    ', '.join(responsible_teachers.mapped('display_name')),
                )
            else:
                # A no-class day, holiday, or incomplete timetable is routed to
                # the administrator queue only; unrelated teachers cannot see it.
                reviewer_message = _(
                    'No teacher is scheduled for this student during the requested '
                    'date/time range. The request was submitted to the School Administrator queue.'
                )
            if request.date_to < request.date_from:
                raise ValidationError(_('The end date must be on or after the start date.'))
            if request.time_period == 'custom':
                if request.date_from != request.date_to:
                    raise ValidationError(_('Specific-hour requests must be for a single day.'))
                if request.time_from < 0 or request.time_to > 24 or request.time_to <= request.time_from:
                    raise ValidationError(_('Enter a valid time range.'))
            date_candidates = self.sudo().search([
                ('id', '!=', request.id),
                ('student_id', '=', request.student_id.id),
                ('state', 'in', ['submitted', 'approved']),
                ('date_from', '<=', request.date_to),
                ('date_to', '>=', request.date_from),
            ], order='date_from, id')
            overlapping = date_candidates.filtered(
                lambda existing: self._leave_requests_overlap(request, existing)
            )[:1]
            if overlapping:
                raise UserError(_(
                    'This request overlaps with another pending or approved leave request (%s).',
                    overlapping.name,
                ))
            request.sudo().write({
                'state': 'submitted',
                'submitted_at': fields.Datetime.now(),
            })
            request.message_post(body=reviewer_message)
        return True

    def action_approve(self):
        self._check_reviewer()
        for request in self:
            if request.state != 'submitted':
                raise UserError(_('Only pending leave requests can be approved.'))
            request.sudo().write({
                'state': 'approved',
                'decision_date': fields.Datetime.now(),
                'decision_by': self.env.user.id,
                'refusal_reason': False,
            })
            request.message_post(body=_('Leave request approved by %s.', self.env.user.display_name))
        return True

    def action_refuse(self):
        self._check_reviewer()
        for request in self:
            if request.state != 'submitted':
                raise UserError(_('Only pending leave requests can be refused.'))
            if not request.teacher_note:
                raise UserError(_('Add a short reason in Teacher Decision Note before refusing this request.'))
            request.sudo().write({
                'state': 'refused',
                'decision_date': fields.Datetime.now(),
                'decision_by': self.env.user.id,
                'refusal_reason': request.teacher_note or False,
            })
            request.message_post(body=_('Leave request not approved by %s.', self.env.user.display_name))
        return True

    def action_cancel(self):
        for request in self:
            if self._is_school_admin():
                pass
            else:
                request._check_student_owner()
            if request.state not in ('draft', 'submitted'):
                raise UserError(_('Only draft or pending leave requests can be cancelled.'))
            request.sudo().write({'state': 'cancelled'})
            request.message_post(body=_('Leave request cancelled.'))
        return True
