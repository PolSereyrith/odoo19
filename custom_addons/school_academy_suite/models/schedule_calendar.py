from collections import Counter, defaultdict
import hashlib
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
        required=False, ondelete='cascade', index=True,
        help='Empty for public-holiday span records.',
    )
    holiday_event_ids = fields.Many2many(
        'custom.calendar.event',
        'school_schedule_event_holiday_rel', 'schedule_event_id', 'holiday_event_id',
        string='Source Public Holidays', copy=False, readonly=True,
    )
    holiday_key = fields.Char(string='Holiday Span Key', index=True, copy=False, readonly=True)
    is_public_holiday = fields.Boolean(string='Public Holiday', default=False, index=True, readonly=True)
    all_day = fields.Boolean(string='All Day', default=False, readonly=True)
    makeup_student_ids = fields.Many2many(
        'school.student',
        'school_schedule_event_makeup_student_rel', 'event_id', 'student_id',
        string='Students with this Make-up Subject', copy=False, readonly=True,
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
        string='Active', compute='_compute_active', store=True, index=True,
    )
    color = fields.Integer(string='Color', compute='_compute_color', store=True)

    _unique_slot_occurrence = models.Constraint(
        'unique(slot_id, occurrence_date)',
        'A timetable period can only have one calendar occurrence per date.',
    )
    _unique_holiday_span = models.Constraint(
        'unique(holiday_key)',
        'A public-holiday span can only be materialized once.',
    )

    @api.depends('is_public_holiday', 'slot_id.schedule_id.active', 'holiday_event_ids.active')
    def _compute_active(self):
        for event in self:
            if event.is_public_holiday or event.holiday_event_ids:
                event.active = bool(event.holiday_event_ids.filtered('active'))
            else:
                event.active = bool(event.slot_id and event.slot_id.schedule_id.active)

    @api.depends('teacher_id', 'classroom_id', 'subject_id', 'is_public_holiday')
    def _compute_color(self):
        for event in self:
            if event.is_public_holiday:
                event.color = 6
                continue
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
            'is_public_holiday': False,
            'all_day': False,
            'holiday_key': False,
        }

    def _sync_school_calendar_events(self):
        """Mirror timetable occurrences into the combined School Calendar.

        My Schedule continues to use this model directly. The mirror lets the
        administrator's School Calendar show every class/teacher timetable
        together with school events, assignment deadlines and holidays.
        """
        if not self:
            return True
        occurrences = self.sudo().exists().filtered(lambda item: bool(item.slot_id))
        if not occurrences:
            return True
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
    def _get_makeup_student_ids_by_slot(self, slots):
        """Map timetable slots to students enrolled in that exact make-up subject.

        A student can be placed in a separate make-up class without changing
        their primary class. Only subjects selected on an approved/enrolled
        make-up registration are linked to that student in the calendar.
        """
        result = defaultdict(set)
        slots = slots.filtered(lambda slot: slot.schedule_id and slot.subject_id)
        if not slots:
            return result

        class_ids = list(set(slots.mapped('schedule_id.classroom_id').ids))
        shifts = list(set(slots.mapped('shift')))
        slot_ids_by_key = defaultdict(list)
        for slot in slots:
            key = (slot.schedule_id.classroom_id.id, slot.shift, slot.subject_id.id)
            slot_ids_by_key[key].append(slot.id)

        enrollments = self.env['enroll.enrollment'].sudo().search([
            ('is_makeup', '=', True),
            ('status', 'in', ['approved', 'enrolled']),
            ('class_id', 'in', class_ids),
            ('shift', 'in', shifts),
        ])
        Student = self.env['school.student'].sudo()
        for enrollment in enrollments:
            student = enrollment.school_student_id
            if not student and enrollment.student_id.school_student_id:
                student = Student.browse(enrollment.student_id.school_student_id).exists()
            if not student:
                continue

            subjects = enrollment._get_makeup_subjects()
            # Use enrollment lines only as a legacy fallback when old records
            # have no resolvable failed-score subject references. Do not union
            # both sources: that could expose non-make-up subjects from a
            # timetable if an old enrollment contains extra subject lines.
            if not subjects:
                subjects = enrollment.line_ids.mapped('subject_id').filtered('active')
            for subject_id in subjects.ids:
                key = (enrollment.class_id.id, enrollment.shift, subject_id)
                for slot_id in slot_ids_by_key.get(key, []):
                    result[slot_id].add(student.id)
        return result

    @api.model
    def _refresh_public_holiday_spans(self, start_date=None, end_date=None, timezone=None):
        """Materialize merged all-day holiday spans in My Schedule.

        Consecutive one-day API records with the same holiday title/country are
        collapsed into one inclusive multi-day calendar block. This prevents
        the overlapping stacked bars produced by separately rendering each
        day of a multi-day festival.
        """
        timezone = timezone or self._school_timezone()
        window_start, window_end = self._calendar_window()
        start_date = start_date or window_start
        end_date = end_date or window_end
        start_local = timezone.localize(datetime.combine(start_date, time.min))
        end_local = timezone.localize(datetime.combine(end_date + timedelta(days=1), time.min))
        start_utc = start_local.astimezone(pytz.UTC).replace(tzinfo=None)
        end_utc = end_local.astimezone(pytz.UTC).replace(tzinfo=None)

        Source = self.env['custom.calendar.event'].sudo()
        source_holidays = Source.search([
            ('active', '=', True),
            '|', '|',
            ('is_public_holiday', '=', True),
            ('school_event_type', '=', 'holiday'),
            ('category', '=', 'holiday'),
            ('start_date', '<', fields.Datetime.to_string(end_utc)),
            ('stop_date', '>', fields.Datetime.to_string(start_utc)),
        ], order='start_date, stop_date, id')

        grouped = defaultdict(list)
        separate_events = []
        for holiday in source_holidays:
            start_value = fields.Datetime.to_datetime(holiday.start_date)
            stop_value = fields.Datetime.to_datetime(holiday.stop_date)
            if not start_value or not stop_value or stop_value <= start_value:
                continue
            if holiday.all_day:
                # The source holiday synchronizer stores date-only all-day
                # boundaries at 00:00 UTC. Preserve those date components so
                # the rendered block matches the dates shown in the holiday
                # sidebar rather than shifting the exclusive end by timezone.
                start_day = start_value.date()
                stop_exclusive = stop_value.date()
                if stop_exclusive <= start_day:
                    stop_exclusive = start_day + timedelta(days=1)
                group_key = (
                    (holiday.name or '').strip().casefold(),
                    (holiday.holiday_country or 'KH').strip().upper(),
                )
                grouped[group_key].append({
                    'record': holiday,
                    'start': start_day,
                    'stop': stop_exclusive,
                })
            else:
                start_local_value = pytz.UTC.localize(start_value).astimezone(timezone)
                stop_local_value = pytz.UTC.localize(stop_value).astimezone(timezone)
                start_day = start_local_value.date()
                stop_exclusive = stop_local_value.date()
                if stop_local_value.time() != time.min:
                    stop_exclusive += timedelta(days=1)
                if stop_exclusive <= start_day:
                    stop_exclusive = start_day + timedelta(days=1)
                separate_events.append({
                    'records': holiday,
                    'name': holiday.name or _('Public Holiday'),
                    'start_datetime': start_value,
                    'stop_datetime': stop_value,
                    'start': start_day,
                    'stop': stop_exclusive,
                    'all_day': False,
                })

        spans = []
        for group_key, items in grouped.items():
            items.sort(key=lambda item: (item['start'], item['stop'], item['record'].id))
            current = None
            for item in items:
                if current and item['start'] <= current['stop']:
                    current['stop'] = max(current['stop'], item['stop'])
                    current['records'] |= item['record']
                else:
                    if current:
                        spans.append(current)
                    current = {
                        'records': item['record'],
                        'name': item['record'].name or _('Public Holiday'),
                        'start': item['start'],
                        'stop': item['stop'],
                        'all_day': True,
                    }
            if current:
                spans.append(current)

        spans.extend(separate_events)
        expected_keys = set()
        existing = self.sudo().with_context(active_test=False).search([
            ('is_public_holiday', '=', True),
            ('holiday_key', '!=', False),
        ])
        existing_by_key = {event.holiday_key: event for event in existing}

        for span in spans:
            records = span['records']
            first_day = span['start']
            stop_exclusive = span['stop']
            if span['all_day']:
                # The calendar treats all-day datetime fields as dates, so
                # keep their date components instead of converting local
                # midnight to UTC (which can move it to the previous day).
                start_value = datetime.combine(first_day, time.min)
                stop_value = datetime.combine(
                    stop_exclusive - timedelta(days=1), time.min
                )
            else:
                start_value = span['start_datetime']
                stop_value = span['stop_datetime']
            source_ids = records.ids
            country = (records[:1].holiday_country or 'KH').strip().upper()
            title_key = (span['name'] or '').strip().casefold()
            raw_key = '%s|%s|%s|%s|%s' % (
                country, title_key, first_day.isoformat(),
                stop_exclusive.isoformat(), 'all_day' if span['all_day'] else 'timed',
            )
            holiday_key = hashlib.sha1(raw_key.encode('utf-8')).hexdigest()
            expected_keys.add(holiday_key)
            values = {
                'name': span['name'],
                'slot_id': False,
                'teacher_id': False,
                'occurrence_date': first_day,
                'start_datetime': fields.Datetime.to_string(start_value),
                'stop_datetime': fields.Datetime.to_string(stop_value),
                'is_public_holiday': True,
                'all_day': span['all_day'],
                'holiday_key': holiday_key,
                'holiday_event_ids': [Command.set(source_ids)],
                'makeup_student_ids': [Command.clear()],
            }
            current = existing_by_key.get(holiday_key)
            if current:
                changed = {}
                for field_name in (
                    'name', 'occurrence_date', 'start_datetime', 'stop_datetime',
                    'is_public_holiday', 'all_day',
                ):
                    current_value = current[field_name]
                    target_value = values[field_name]
                    if field_name in ('start_datetime', 'stop_datetime') and current_value:
                        current_value = fields.Datetime.to_string(current_value)
                    elif field_name == 'occurrence_date' and current_value:
                        current_value = fields.Date.to_string(current_value)
                    elif field_name == 'occurrence_date':
                        target_value = fields.Date.to_string(target_value)
                    if current_value != target_value:
                        changed[field_name] = values[field_name]
                if current.holiday_event_ids.ids != source_ids:
                    changed['holiday_event_ids'] = values['holiday_event_ids']
                if current.slot_id:
                    changed['slot_id'] = False
                if current.makeup_student_ids:
                    changed['makeup_student_ids'] = [Command.clear()]
                if changed:
                    current.write(changed)
            else:
                self.sudo().create(values)

        stale = existing.filtered(lambda event: event.holiday_key not in expected_keys)
        if stale:
            stale.unlink()
        return len(spans)

    @api.model
    def _refresh_makeup_timetable_calendar_pairs(self, pairs):
        """Refresh calendar links for the affected (class, shift) make-up scopes."""
        pairs = {(class_id, shift) for class_id, shift in (pairs or set()) if class_id and shift}
        if not pairs:
            return True
        Schedule = self.env['enroll.schedule'].sudo()
        class_ids = list({class_id for class_id, _shift in pairs})
        shifts = list({shift for _class_id, shift in pairs})
        schedules = Schedule.search([
            ('active', '=', True),
            ('classroom_id', 'in', class_ids),
            ('shift', 'in', shifts),
        ])
        slots = schedules.mapped('slot_ids').filtered(
            lambda slot: (slot.schedule_id.classroom_id.id, slot.shift) in pairs
        )
        if slots:
            self.sudo()._refresh_occurrences(slot_ids=slots.ids)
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
            ('slot_id', '!=', False),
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
        makeup_students_by_slot = self._get_makeup_student_ids_by_slot(slots)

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
                        values['makeup_student_ids'] = [
                            Command.set(sorted(makeup_students_by_slot.get(slot.id, set())))
                        ]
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
                            target_makeup_student_ids = sorted(makeup_students_by_slot.get(slot.id, set()))
                            if current.makeup_student_ids.ids != target_makeup_student_ids:
                                changed['makeup_student_ids'] = values['makeup_student_ids']
                            if current.is_public_holiday or current.holiday_event_ids:
                                changed.update({
                                    'is_public_holiday': False,
                                    'all_day': False,
                                    'holiday_key': False,
                                    'holiday_event_ids': [Command.clear()],
                                })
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

        if slot_ids is None:
            self._refresh_public_holiday_spans(start_date, end_date, timezone)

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


class EnrollmentEnrollment(models.Model):
    _inherit = 'enroll.enrollment'

    def _get_makeup_calendar_pairs(self):
        return {
            (record.class_id.id, record.shift)
            for record in self
            if record.is_makeup and record.class_id and record.shift
        }

    @api.model
    def _refresh_makeup_calendar_pairs(self, pairs):
        if pairs:
            self.env['school.schedule.calendar.event'].sudo()._refresh_makeup_timetable_calendar_pairs(pairs)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._refresh_makeup_calendar_pairs(records._get_makeup_calendar_pairs())
        return records

    def write(self, vals):
        relevant_fields = {
            'is_makeup', 'status', 'class_id', 'shift', 'student_id',
            'school_student_id', 'failed_subject_line_id', 'failed_subject_line_ids',
            'line_ids',
        }
        old_pairs = self._get_makeup_calendar_pairs() if relevant_fields.intersection(vals) else set()
        result = super().write(vals)
        if old_pairs or relevant_fields.intersection(vals):
            self._refresh_makeup_calendar_pairs(old_pairs | self._get_makeup_calendar_pairs())
        return result

    def unlink(self):
        old_pairs = self._get_makeup_calendar_pairs()
        result = super().unlink()
        self._refresh_makeup_calendar_pairs(old_pairs)
        return result


class EnrollmentSubjectLine(models.Model):
    _inherit = 'enroll.enrollment.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        enrollments = lines.mapped('enrollment_id').filtered('is_makeup')
        pairs = enrollments._get_makeup_calendar_pairs()
        self.env['enroll.enrollment']._refresh_makeup_calendar_pairs(pairs)
        return lines

    def write(self, vals):
        old_enrollments = self.mapped('enrollment_id').filtered('is_makeup')
        old_pairs = old_enrollments._get_makeup_calendar_pairs()
        result = super().write(vals)
        new_enrollments = self.mapped('enrollment_id').filtered('is_makeup')
        new_pairs = new_enrollments._get_makeup_calendar_pairs()
        self.env['enroll.enrollment']._refresh_makeup_calendar_pairs(old_pairs | new_pairs)
        return result

    def unlink(self):
        old_enrollments = self.mapped('enrollment_id').filtered('is_makeup')
        old_pairs = old_enrollments._get_makeup_calendar_pairs()
        result = super().unlink()
        self.env['enroll.enrollment']._refresh_makeup_calendar_pairs(old_pairs)
        return result
