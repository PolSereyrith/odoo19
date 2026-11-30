from datetime import datetime, time, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class CustomCalendarEvent(models.Model):
    _inherit = 'custom.calendar.event'

    calendar_stop_date = fields.Datetime(
        compute='_compute_calendar_stop_date',
        inverse='_inverse_calendar_stop_date',
        store=True,
        index=True,
    )
    schedule_calendar_event_id = fields.Many2one(
        'school.schedule.calendar.event', string='Timetable Occurrence',
        index=True, copy=False, readonly=True, ondelete='cascade',
    )
    schedule_subject_id = fields.Many2one(
        'enroll.subject', string='Scheduled Subject',
        related='schedule_calendar_event_id.subject_id', store=True, readonly=True,
    )
    schedule_teacher_id = fields.Many2one(
        'school.teacher', string='Scheduled Teacher',
        related='schedule_calendar_event_id.teacher_id', store=True, index=True, readonly=True,
    )
    schedule_classroom_id = fields.Many2one(
        'school.classroom', string='Scheduled Class',
        related='schedule_calendar_event_id.classroom_id', store=True, index=True, readonly=True,
    )
    schedule_shift = fields.Selection(
        related='schedule_calendar_event_id.shift', string='Scheduled Shift', store=True, readonly=True,
    )
    schedule_period = fields.Selection(
        related='schedule_calendar_event_id.period', string='Scheduled Period', store=True, readonly=True,
    )
    schedule_room = fields.Char(
        related='schedule_calendar_event_id.room', string='Scheduled Room', store=True, readonly=True,
    )

    _unique_schedule_calendar_event = models.Constraint(
        'unique(schedule_calendar_event_id)',
        'A timetable occurrence can only have one School Calendar event.',
    )

    audience = fields.Selection([
        ('all_school', 'Everyone at School'),
        ('students', 'Students'),
        ('teachers', 'Teachers'),
        ('selected', 'Selected Students / Teachers / Classes'),
    ], string='Audience', default='all_school', required=True, index=True)
    school_student_ids = fields.Many2many(
        'school.student', 'school_calendar_event_student_rel',
        'event_id', 'student_id', string='Students',
    )
    school_teacher_ids = fields.Many2many(
        'school.teacher', 'school_calendar_event_teacher_rel',
        'event_id', 'teacher_id', string='Teachers',
    )
    classroom_ids = fields.Many2many(
        'school.classroom', 'school_calendar_event_class_rel',
        'event_id', 'classroom_id', string='Classes',
    )
    school_event_type = fields.Selection([
        ('general', 'School Event'),
        ('assignment', 'Assignment Deadline'),
        ('exam', 'Examination'),
        ('holiday', 'Public Holiday'),
    ], string='School Event Type', default='general', index=True)
    assignment_id = fields.Many2one(
        'school.assignment', string='Assignment', readonly=True, copy=False,
        ondelete='set null', index=True,
    )
    exam_id = fields.Many2one(
        'school.exam', string='Examination', readonly=True, copy=False,
        ondelete='set null', index=True,
    )

    @api.depends(
        'stop_date', 'all_day', 'is_public_holiday',
        'school_event_type', 'category',
    )
    def _compute_calendar_stop_date(self):
        for event in self:
            stop_date = fields.Datetime.to_datetime(event.stop_date)
            is_holiday = (
                event.is_public_holiday
                or event.school_event_type == 'holiday'
                or event.category == 'holiday'
            )
            if stop_date and event.all_day and is_holiday:
                stop_date -= timedelta(days=1)
            event.calendar_stop_date = stop_date

    def _inverse_calendar_stop_date(self):
        for event in self:
            stop_date = fields.Datetime.to_datetime(event.calendar_stop_date)
            is_holiday = (
                event.is_public_holiday
                or event.school_event_type == 'holiday'
                or event.category == 'holiday'
            )
            if stop_date and event.all_day and is_holiday:
                stop_date += timedelta(days=1)
            event.stop_date = fields.Datetime.to_string(stop_date) if stop_date else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            is_holiday = bool(
                vals.get('is_public_holiday')
                or vals.get('school_event_type') == 'holiday'
                or vals.get('category') == 'holiday'
            )
            if is_holiday:
                # A manually-created holiday must behave exactly like an API-synced
                # public holiday so attendance and role calendars cannot miss it.
                vals.update({
                    'is_public_holiday': True,
                    'audience': 'all_school',
                    'school_event_type': 'holiday',
                })
        records = super().create(vals_list)
        if (
            not self.env.context.get('skip_schedule_holiday_refresh')
            and any(
                record.is_public_holiday
                or record.school_event_type == 'holiday'
                or record.category == 'holiday'
                for record in records
            )
        ):
            self.env['school.schedule.calendar.event'].sudo()._refresh_public_holiday_spans()
        return records

    @api.model
    def _sync_cambodian_holidays(self, year=None):
        # Suppress per-record refreshes while the API imports a full year, then
        # refresh the combined My Schedule holidays once after synchronization.
        result = super(
            CustomCalendarEvent,
            self.with_context(skip_schedule_holiday_refresh=True),
        )._sync_cambodian_holidays(year)
        self.env['school.schedule.calendar.event'].sudo()._refresh_public_holiday_spans()
        return result

    @api.model
    def _is_school_holiday(self, target_date=None):
        """Return True when a synced Cambodian public holiday overlaps target_date."""
        target_date = target_date or fields.Date.context_today(self)
        if isinstance(target_date, str):
            target_date = fields.Date.from_string(target_date)
        start = datetime.combine(target_date, time.min)
        end = start + timedelta(days=1)
        return bool(self.sudo().search_count([
            ('active', '=', True),
            '|', '|',
            ('is_public_holiday', '=', True),
            ('school_event_type', '=', 'holiday'),
            ('category', '=', 'holiday'),
            ('start_date', '<', fields.Datetime.to_string(end)),
            ('stop_date', '>', fields.Datetime.to_string(start)),
        ]))

    @api.model
    def action_open_my_school_calendar(self):
        user = self.env.user
        domain = [('active', '=', True)]
        if user.has_group('school_system.group_school_admin') or user.has_group('base.group_system'):
            pass
        elif user.has_group('school_system.group_school_student'):
            student = self.env['school.student'].sudo().search([('user_id', '=', user.id)], limit=1)
            if not student:
                raise UserError(_('No student profile is linked to this account.'))
            class_ids = set(student.class_id.ids)
            class_ids.update(user.sudo().school_makeup_class_ids.ids)
            domain = ['|', '|', '|', '|', '|',
                ('is_public_holiday', '=', True),
                ('school_event_type', '=', 'holiday'),
                ('category', '=', 'holiday'),
                ('audience', '=', 'all_school'),
                '&', ('audience', '=', 'students'),
                '|', ('school_student_ids', 'in', [student.id]), ('classroom_ids', 'in', sorted(class_ids)),
                '&', ('audience', '=', 'selected'),
                '|', ('school_student_ids', 'in', [student.id]), ('classroom_ids', 'in', sorted(class_ids)),
            ]
        elif user.has_group('school_system.group_school_teacher'):
            teacher = self.env['school.teacher'].sudo().search([('user_id', '=', user.id)], limit=1)
            if not teacher:
                raise UserError(_('No teacher profile is linked to this account.'))
            class_ids = self.env['enroll.schedule.slot'].sudo().search([
                ('teacher_id', '=', teacher.id), ('schedule_id.active', '=', True),
            ]).mapped('schedule_id.classroom_id').ids
            domain = ['|', '|', '|', '|', '|',
                ('is_public_holiday', '=', True),
                ('school_event_type', '=', 'holiday'),
                ('category', '=', 'holiday'),
                ('audience', '=', 'all_school'),
                '&', ('audience', '=', 'teachers'),
                '|', ('school_teacher_ids', 'in', [teacher.id]), ('classroom_ids', 'in', class_ids),
                '&', ('audience', '=', 'selected'),
                '|', ('school_teacher_ids', 'in', [teacher.id]), ('classroom_ids', 'in', class_ids),
            ]
        action = self.env.ref('custom_calendar.action_custom_calendar').read()[0]
        action.update({'domain': domain, 'context': {'default_category': 'school'}})
        return action

    @api.model
    def action_open_school_holidays(self):
        action = self.env.ref('custom_calendar.action_custom_calendar_holidays').read()[0]
        action['domain'] = [
            ('active', '=', True), '|', '|',
            ('is_public_holiday', '=', True),
            ('school_event_type', '=', 'holiday'),
            ('category', '=', 'holiday'),
        ]
        return action

    def write(self, vals):
        is_admin = (
            self.env.user.has_group('school_system.group_school_admin')
            or self.env.user.has_group('base.group_system')
        )
        is_holiday_record = any(
            event.is_public_holiday or event.school_event_type == 'holiday' or event.category == 'holiday'
            for event in self
        )
        will_be_holiday = is_holiday_record or bool(
            vals.get('is_public_holiday')
            or vals.get('school_event_type') == 'holiday'
            or vals.get('category') == 'holiday'
        )
        if is_holiday_record and not is_admin:
            raise AccessError(_('Public holidays are maintained by school administrators.'))
        if (vals.get('school_event_type') == 'holiday' or vals.get('category') == 'holiday'):
            if not is_admin:
                raise AccessError(_('Only school administrators can create or change public holidays.'))
            vals = dict(vals, is_public_holiday=True, audience='all_school', school_event_type='holiday')
        result = super().write(vals)
        if will_be_holiday and not self.env.context.get('skip_schedule_holiday_refresh'):
            self.env['school.schedule.calendar.event'].sudo()._refresh_public_holiday_spans()
        return result

    def unlink(self):
        was_holiday = any(
            event.is_public_holiday or event.school_event_type == 'holiday' or event.category == 'holiday'
            for event in self
        )
        if was_holiday and not (
            self.env.user.has_group('school_system.group_school_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_('Public holidays cannot be deleted by this account.'))
        result = super().unlink()
        if was_holiday and not self.env.context.get('skip_schedule_holiday_refresh'):
            self.env['school.schedule.calendar.event'].sudo()._refresh_public_holiday_spans()
        return result


class SchoolAttendance(models.Model):
    _inherit = 'school.attendance'

    @api.model
    def _ensure_today_attendance_for_snapshots(self, snapshots, today=None):
        target_date = today or fields.Date.context_today(self)
        if self.env['custom.calendar.event'].sudo()._is_school_holiday(target_date):
            return 0
        return super()._ensure_today_attendance_for_snapshots(snapshots, today=target_date)

    @api.model
    def _cron_generate_daily_attendance(self):
        today = fields.Date.context_today(self)
        if self.env['custom.calendar.event'].sudo()._is_school_holiday(today):
            # Keep enrollment snapshots synchronized even though no attendance is
            # generated on a holiday. The base cron normally does both operations.
            self.env['enroll.enrollment'].sudo()._sync_active_school_subject_snapshots()
            return True
        return super()._cron_generate_daily_attendance()


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    def action_prepare_shift_attendance(self):
        today = fields.Date.context_today(self)
        if self.env['custom.calendar.event'].sudo()._is_school_holiday(today):
            raise UserError(_('%s is a public holiday. Attendance cannot be generated today.') % today)
        return super().action_prepare_shift_attendance()


class EnrollmentScheduleSlot(models.Model):
    _inherit = 'enroll.schedule.slot'

    @api.model
    def action_open_my_schedule(self):
        user = self.env.user
        domain = [('schedule_id.active', '=', True), ('subject_id', '!=', False)]
        if user.has_group('school_system.group_school_teacher'):
            teacher = self.env['school.teacher'].sudo().search([('user_id', '=', user.id)], limit=1)
            if not teacher:
                raise UserError(_('No teacher profile is linked to this account.'))
            domain += [('teacher_id', '=', teacher.id)]
            title = _('My Teaching Schedule')
        elif user.has_group('school_system.group_school_student'):
            student = self.env['school.student'].sudo().search([('user_id', '=', user.id)], limit=1)
            if not student:
                raise UserError(_('No student profile is linked to this account.'))
            regular_domain = [
                ('schedule_id.classroom_id', '=', student.class_id.id),
                ('schedule_id.shift', '=', student.shift or False),
            ]
            makeup_ids = user.sudo().school_makeup_schedule_ids.ids
            if makeup_ids:
                domain += ['|', '&', *regular_domain, ('schedule_id', 'in', makeup_ids)]
            else:
                domain += regular_domain
            subject_ids = student.subject_ids.filtered('active').mapped('enroll_subject_id').ids
            if subject_ids:
                domain += [('subject_id', 'in', subject_ids)]
            title = _('My Study Schedule')
        else:
            raise AccessError(_('This schedule is available to teacher and student accounts.'))
        return {
            'type': 'ir.actions.act_window', 'name': title,
            'res_model': 'enroll.schedule.slot', 'view_mode': 'list',
            'views': [(self.env.ref('school_academy_suite.view_enroll_schedule_slot_my_list').id, 'list')],
            'domain': domain,
            'context': {'create': False, 'edit': False, 'delete': False},
        }
