from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

import pytz

from odoo import api, fields, models, _, Command


DAY_INDEX = {
    'monday': 0,
    'tuesday': 1,
    'wednesday': 2,
    'thursday': 3,
    'friday': 4,
}


class SchoolScheduleCalendarEvent(models.Model):
    """Dated occurrences of the recurring school timetable.

    The Enrollment timetable stores a weekly pattern (weekday + float hours).
    Odoo's native calendar needs real datetimes, so this model materializes
    those patterns into dated, read-only calendar events over a rolling window.
    """

    _name = 'school.schedule.calendar.event'
    _description = 'School Timetable Calendar Event'
    _order = 'start_datetime, name, id'

    name = fields.Char(string='Subject', required=True, index=True)
    start_datetime = fields.Datetime(string='Start', required=True, index=True)
    stop_datetime = fields.Datetime(string='End', required=True, index=True)
    occurrence_date = fields.Date(string='Date', required=True, index=True)

    slot_id = fields.Many2one(
        'enroll.schedule.slot', string='Timetable Period',
        required=True, ondelete='cascade', index=True,
    )
    schedule_id = fields.Many2one(
        'enroll.schedule', related='slot_id.schedule_id',
        string='Timetable', store=True, index=True, readonly=True,
    )
    classroom_id = fields.Many2one(
        'school.classroom', related='slot_id.schedule_id.classroom_id',
        string='Class', store=True, index=True, readonly=True,
    )
    # Store the effective teacher for this dated occurrence. Usually this is
    # the timetable slot's teacher_id. For legacy timetables where the teacher
    # assignment is stored on active student-subject snapshots instead, the
    # refresh routine resolves the class/shift/subject teacher as a fallback.
    teacher_id = fields.Many2one(
        'school.teacher', string='Teacher', index=True, readonly=True,
    )
    subject_id = fields.Many2one(
        'enroll.subject', related='slot_id.subject_id',
        string='Subject', store=True, index=True, readonly=True,
    )
    shift = fields.Selection(
        related='slot_id.shift', string='Shift', store=True, readonly=True,
    )
    period = fields.Selection(
        related='slot_id.period', string='Period', store=True, readonly=True,
    )
    room = fields.Char(
        related='slot_id.room', string='Room', store=True, readonly=True,
    )
    active = fields.Boolean(
        related='slot_id.schedule_id.active', store=True, index=True, readonly=True,
    )
    color = fields.Integer(string='Color', compute='_compute_color', store=True)

    _unique_slot_occurrence = models.Constraint(
        'unique(slot_id, occurrence_date)',
        'A timetable period can only have one calendar occurrence per date.',
    )

    @api.depends('teacher_id', 'classroom_id', 'subject_id')
    def _compute_color(self):
        for event in self:
            color_source = event.teacher_id or event.subject_id or event.classroom_id
            event.color = (color_source.id % 12) if color_source else 0

    @api.model
    def _school_timezone(self):
        configured = self.env['ir.config_parameter'].sudo().get_param(
            'school_system.schedule_timezone'
        )
        timezone_name = (
            configured
            or self.env.company.partner_id.tz
            or 'Asia/Phnom_Penh'
        )
        try:
            return pytz.timezone(timezone_name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone('Asia/Phnom_Penh')

    @api.model
    def _calendar_window(self):
        timezone = self._school_timezone()
        today = datetime.now(timezone).date()
        # Keep a short past buffer for previous-week navigation and a two-year
        # future horizon for academic-year planning.
        return today - timedelta(days=28), today + timedelta(days=730)

    @api.model
    def _local_to_utc(self, local_date, hour_value, timezone):
        minutes = int(round(float(hour_value or 0.0) * 60))
        minutes = max(0, min(minutes, 24 * 60))
        hour, minute = divmod(minutes, 60)
        if hour == 24:
            local_date = local_date + timedelta(days=1)
            hour, minute = 0, 0
        local_naive = datetime.combine(local_date, time(hour, minute))
        try:
            local_aware = timezone.localize(local_naive, is_dst=None)
        except (pytz.AmbiguousTimeError, pytz.NonExistentTimeError):
            # Cambodia has no DST, but this fallback keeps other configured
            # school timezones usable if the setting is changed later.
            local_aware = timezone.localize(local_naive, is_dst=True)
        return local_aware.astimezone(pytz.UTC).replace(tzinfo=None)

    @api.model
    def _get_school_holiday_dates(self, start_date, end_date, timezone):
        """Return local school dates covered by imported or manual holidays."""
        start_local = timezone.localize(datetime.combine(start_date, time.min))
        end_local = timezone.localize(datetime.combine(end_date + timedelta(days=1), time.min))
        start_utc = start_local.astimezone(pytz.UTC).replace(tzinfo=None)
        end_utc = end_local.astimezone(pytz.UTC).replace(tzinfo=None)
        holidays = self.env['custom.calendar.event'].sudo().search([
            ('active', '=', True),
            '|', '|',
            ('is_public_holiday', '=', True),
            ('school_event_type', '=', 'holiday'),
            ('category', '=', 'holiday'),
            ('start_date', '<', fields.Datetime.to_string(end_utc)),
            ('stop_date', '>', fields.Datetime.to_string(start_utc)),
        ])
        holiday_dates = set()
        for holiday in holidays:
            start_value = fields.Datetime.to_datetime(holiday.start_date)
            stop_value = fields.Datetime.to_datetime(holiday.stop_date)
            if not start_value or not stop_value:
                continue
            start_day = pytz.UTC.localize(start_value).astimezone(timezone).date()
            stop_local = pytz.UTC.localize(stop_value).astimezone(timezone)
            # Odoo's all-day events use an exclusive end boundary.
            stop_day_exclusive = stop_local.date()
            if not holiday.all_day and stop_local.time() != time.min:
                stop_day_exclusive += timedelta(days=1)
            current = start_day
            while current < stop_day_exclusive:
                if start_date <= current <= end_date:
                    holiday_dates.add(current)
                current += timedelta(days=1)
        return holiday_dates

    @api.model
    def _get_effective_teacher_by_slot(self, slots):
        """Resolve teachers for timetable periods, including legacy assignments.

        The authoritative assignment remains ``slot.teacher_id``. Older
        enrollment data can, however, retain the subject teacher only on
        ``school.student.subject`` snapshots. In that case use the most common
        active teacher for the exact class + shift + subject combination. This
        lets teachers see the same timetable occurrences students see without
        exposing unrelated class schedules.
        """
        teacher_by_slot = {
            slot.id: slot.teacher_id.id
            for slot in slots if slot.teacher_id
        }
        unassigned = slots.filtered(lambda slot: not slot.teacher_id)
        if not unassigned:
            return teacher_by_slot

        classroom_ids = list(set(unassigned.mapped('schedule_id.classroom_id').ids))
        subject_ids = list(set(unassigned.mapped('subject_id').ids))
        shifts = list(set(unassigned.mapped('shift')))
        if not classroom_ids or not subject_ids or not shifts:
            return teacher_by_slot

        snapshots = self.env['school.student.subject'].sudo().search([
            ('active', '=', True),
            ('teacher_id', '!=', False),
            ('class_id', 'in', classroom_ids),
            ('shift', 'in', shifts),
            ('enroll_subject_id', 'in', subject_ids),
        ])
        teacher_counts = defaultdict(Counter)
        for snapshot in snapshots:
            key = (
                snapshot.class_id.id,
                snapshot.shift,
                snapshot.enroll_subject_id.id,
            )
            teacher_counts[key][snapshot.teacher_id.id] += 1

        for slot in unassigned:
            key = (
                slot.schedule_id.classroom_id.id,
                slot.shift,
                slot.subject_id.id,
            )
            counts = teacher_counts.get(key)
            if counts:
                # Deterministic tie-breaking avoids random changes between runs.
                teacher_id = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]
                teacher_by_slot[slot.id] = teacher_id
        return teacher_by_slot

    @api.model
    def _build_occurrence_values(self, slot, occurrence_date, timezone, teacher_id=False):
        start_utc = self._local_to_utc(occurrence_date, slot.start_time, timezone)
        stop_utc = self._local_to_utc(occurrence_date, slot.end_time, timezone)
        if stop_utc <= start_utc:
            return False
        subject_name = slot.subject_id.display_name or _('Class')
        classroom_name = slot.schedule_id.classroom_id.display_name
        title = '%s — %s' % (subject_name, classroom_name) if classroom_name else subject_name
        return {
            'name': title,
            'slot_id': slot.id,
            'teacher_id': teacher_id or False,
            'occurrence_date': occurrence_date,
            'start_datetime': fields.Datetime.to_string(start_utc),
            'stop_datetime': fields.Datetime.to_string(stop_utc),
        }

    def _sync_school_calendar_events(self):
        """Mirror timetable occurrences into the combined School Calendar.

        My Schedule continues to use this model directly. The mirror lets the
        administrator's School Calendar show every class/teacher timetable
        together with school events, assignment deadlines and holidays.
        """
        if not self:
            return True
        occurrences = self.sudo().exists()
        CalendarEvent = self.env['custom.calendar.event'].sudo()
        existing_events = CalendarEvent.search([
            ('schedule_calendar_event_id', 'in', occurrences.ids),
        ])
        by_occurrence = {
            event.schedule_calendar_event_id.id: event
            for event in existing_events
        }
        creates = []
        for occurrence in occurrences:
            teacher = occurrence.teacher_id
            classroom = occurrence.classroom_id
            subject = occurrence.subject_id
            details = [
                _('Subject: %s') % (subject.display_name or ''),
                _('Class: %s') % (classroom.display_name or ''),
                _('Teacher: %s') % (teacher.display_name or _('Not assigned')),
                _('Shift: %s') % (occurrence.shift or ''),
                _('Period: %s') % (occurrence.period or ''),
            ]
            if occurrence.room:
                details.append(_('Room: %s') % occurrence.room)
            values = {
                'name': occurrence.name,
                'start_date': fields.Datetime.to_string(occurrence.start_datetime),
                'stop_date': fields.Datetime.to_string(occurrence.stop_datetime),
                'all_day': False,
                'location': occurrence.room or False,
                'description': '\n'.join(details),
                'category': 'school',
                'audience': 'selected',
                'school_event_type': 'general',
                'school_student_ids': [Command.clear()],
                'school_teacher_ids': [Command.set(teacher.ids)],
                'classroom_ids': [Command.set(classroom.ids)],
                'schedule_calendar_event_id': occurrence.id,
                'active': bool(occurrence.active),
            }
            current = by_occurrence.get(occurrence.id)
            if current:
                changed = {}
                for field_name in (
                    'name', 'start_date', 'stop_date', 'all_day', 'location',
                    'description', 'category', 'audience', 'school_event_type',
                    'active',
                ):
                    current_value = current[field_name]
                    target_value = values[field_name]
                    if field_name in ('start_date', 'stop_date') and current_value:
                        current_value = fields.Datetime.to_string(current_value)
                    if current_value != target_value:
                        changed[field_name] = target_value
                if current.school_teacher_ids.ids != teacher.ids:
                    changed['school_teacher_ids'] = values['school_teacher_ids']
                if current.classroom_ids.ids != classroom.ids:
                    changed['classroom_ids'] = values['classroom_ids']
                if current.school_student_ids:
                    changed['school_student_ids'] = values['school_student_ids']
                if changed:
                    current.write(changed)
            else:
                creates.append(values)
        for offset in range(0, len(creates), 500):
            CalendarEvent.create(creates[offset:offset + 500])
        return True

    @api.model
    def _refresh_occurrences(self, slot_ids=None):
        """Idempotently create/update future weekly timetable occurrences."""
        start_date, end_date = self._calendar_window()
        timezone = self._school_timezone()
        holiday_dates = self._get_school_holiday_dates(start_date, end_date, timezone)

        Slot = self.env['enroll.schedule.slot'].sudo()
        slot_domain = [
            ('schedule_id.active', '=', True),
            ('subject_id', '!=', False),
        ]
        occurrence_domain = [
            ('occurrence_date', '>=', start_date),
            ('occurrence_date', '<=', end_date),
        ]
        if slot_ids is not None:
            slot_ids = list(set(slot_ids))
            slot_domain.append(('id', 'in', slot_ids))
            occurrence_domain.append(('slot_id', 'in', slot_ids))

        slots = Slot.search(slot_domain)
        existing = self.sudo().search(occurrence_domain)
        existing_by_key = {
            (event.slot_id.id, event.occurrence_date): event
            for event in existing
        }
        expected_keys = set()
        creates = []
        updates = []
        teacher_by_slot = self._get_effective_teacher_by_slot(slots)

        for slot in slots:
            weekday = DAY_INDEX.get(slot.day)
            if weekday is None:
                continue
            first_day = start_date + timedelta(days=(weekday - start_date.weekday()) % 7)
            occurrence_date = first_day
            while occurrence_date <= end_date:
                if occurrence_date not in holiday_dates:
                    values = self._build_occurrence_values(
                        slot, occurrence_date, timezone,
                        teacher_id=teacher_by_slot.get(slot.id),
                    )
                    if values:
                        key = (slot.id, occurrence_date)
                        expected_keys.add(key)
                        current = existing_by_key.get(key)
                        if not current:
                            creates.append(values)
                        else:
                            changed = {}
                            for field_name in ('name', 'teacher_id', 'start_datetime', 'stop_datetime'):
                                current_value = current[field_name]
                                if field_name == 'teacher_id':
                                    current_value = current_value.id or False
                                elif field_name in ('start_datetime', 'stop_datetime') and current_value:
                                    current_value = fields.Datetime.to_string(current_value)
                                if current_value != values[field_name]:
                                    changed[field_name] = values[field_name]
                            if changed:
                                updates.append((current, changed))
                occurrence_date += timedelta(days=7)

        for event, values in updates:
            event.write(values)

        # Chunk inserts to keep memory and SQL statements bounded on larger schools.
        for offset in range(0, len(creates), 500):
            self.sudo().create(creates[offset:offset + 500])

        stale = existing.filtered(
            lambda event: (event.slot_id.id, event.occurrence_date) not in expected_keys
        )
        if stale:
            stale.unlink()

        # Include unchanged events as well: this backfills mirrors on module
        # upgrade and repairs any missing School Calendar entries idempotently.
        current_occurrences = self.sudo().search(occurrence_domain)
        current_occurrences._sync_school_calendar_events()

        return len(creates) + len(updates)

    @api.model
    def _cron_refresh_occurrences(self):
        self._refresh_occurrences()
        return True


class EnrollmentSchedule(models.Model):
    _inherit = 'enroll.schedule'

    def write(self, vals):
        result = super().write(vals)
        if {'active', 'classroom_id', 'shift'}.intersection(vals):
            slot_ids = self.mapped('slot_ids').ids
            if slot_ids:
                self.env['school.schedule.calendar.event'].sudo()._refresh_occurrences(
                    slot_ids=slot_ids
                )
        return result


class EnrollmentScheduleSlot(models.Model):
    _inherit = 'enroll.schedule.slot'

    @api.model_create_multi
    def create(self, vals_list):
        slots = super().create(vals_list)
        if not self.env.context.get('skip_schedule_calendar_refresh'):
            self.env['school.schedule.calendar.event'].sudo()._refresh_occurrences(
                slot_ids=slots.ids
            )
        return slots

    def write(self, vals):
        result = super().write(vals)
        relevant_fields = {
            'schedule_id', 'day', 'period', 'start_time', 'end_time',
            'subject_id', 'teacher_id', 'room',
        }
        if relevant_fields.intersection(vals) and not self.env.context.get('skip_schedule_calendar_refresh'):
            self.env['school.schedule.calendar.event'].sudo()._refresh_occurrences(
                slot_ids=self.ids
            )
        return result
