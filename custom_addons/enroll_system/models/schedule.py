from math import factorial

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


SHIFT_SELECTION = [
    ('morning', 'Morning'),
    ('afternoon', 'Afternoon'),
    ('night', 'Night'),
]

YEAR_SELECTION = [
    ('1', 'Year 1'),
    ('2', 'Year 2'),
    ('3', 'Year 3'),
    ('4', 'Year 4'),
]

DAY_SELECTION = [
    ('monday', 'Monday'),
    ('tuesday', 'Tuesday'),
    ('wednesday', 'Wednesday'),
    ('thursday', 'Thursday'),
    ('friday', 'Friday'),
]

SHIFT_PERIODS = {
    'morning': [(1, 8.0, 10.0), (2, 10.0, 12.0)],
    'afternoon': [(1, 13.0, 15.0), (2, 15.0, 17.0)],
    'night': [(1, 18.0, 20.0), (2, 20.0, 22.0)],
}


class EnrollmentSchedule(models.Model):
    _name = 'enroll.schedule'
    _description = 'Class Study Schedule'
    _rec_name = 'name'
    _order = 'classroom_id, year_level, shift_order'

    name = fields.Char(string='Schedule', compute='_compute_name', store=True)
    classroom_id = fields.Many2one(
        'school.classroom', string='Class', ondelete='cascade', index=True,
    )
    year_level = fields.Selection(YEAR_SELECTION, string='Year', required=True)
    shift = fields.Selection(SHIFT_SELECTION, string='Shift', required=True, readonly=True)
    shift_order = fields.Integer(compute='_compute_shift_order', store=True)
    active = fields.Boolean(default=True)
    slot_ids = fields.One2many(
        'enroll.schedule.slot', 'schedule_id', string='Timetable Slots',
    )

    def init(self):
        # Remove the legacy shared year/shift constraint so each class can own
        # an independent timetable for the same shift.
        self.env.cr.execute(
            'ALTER TABLE enroll_schedule DROP CONSTRAINT IF EXISTS enroll_schedule_unique_year_shift'
        )

    _sql_constraints = [
        (
            'unique_class_shift_schedule',
            'unique(classroom_id, shift)',
            'A classroom can only have one timetable per shift.',
        ),
    ]

    @api.depends('classroom_id.name', 'classroom_id.code', 'year_level', 'shift')
    def _compute_name(self):
        year_names = dict(YEAR_SELECTION)
        shift_names = dict(SHIFT_SELECTION)
        for schedule in self:
            shift = shift_names.get(schedule.shift, '')
            if schedule.classroom_id:
                schedule.name = '%s - %s' % (schedule.classroom_id.display_name, shift)
            else:
                schedule.name = '%s - %s (Template)' % (
                    year_names.get(schedule.year_level, 'Year'), shift,
                )

    @api.depends('shift')
    def _compute_shift_order(self):
        order = {'morning': 1, 'afternoon': 2, 'night': 3}
        for schedule in self:
            schedule.shift_order = order.get(schedule.shift, 99)

    @api.onchange('classroom_id')
    def _onchange_classroom_id(self):
        for schedule in self:
            if schedule.classroom_id:
                schedule.year_level = schedule.classroom_id.year_level

    @api.constrains('classroom_id', 'year_level')
    def _check_class_year(self):
        for schedule in self:
            if (
                schedule.classroom_id
                and schedule.year_level != schedule.classroom_id.year_level
            ):
                raise ValidationError(
                    'The timetable year must match the selected classroom year.'
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            classroom_id = vals.get('classroom_id')
            if classroom_id and not vals.get('year_level'):
                classroom = self.env['school.classroom'].browse(classroom_id)
                vals['year_level'] = classroom.year_level
        schedules = super().create(vals_list)
        for schedule in schedules:
            schedule._ensure_slots()
            schedule._auto_assign_subjects_if_empty()
        return schedules

    def write(self, vals):
        result = super().write(vals)
        if 'shift' in vals:
            for schedule in self:
                schedule._ensure_slots()
        if 'year_level' in vals:
            for schedule in self:
                schedule._auto_assign_subjects_if_empty()
        return result

    def _ensure_slots(self):
        Slot = self.env['enroll.schedule.slot']
        day_orders = {day: index for index, (day, _label) in enumerate(DAY_SELECTION, 1)}
        for schedule in self:
            periods = SHIFT_PERIODS.get(schedule.shift, [])
            existing = {(slot.day, slot.period) for slot in schedule.slot_ids}
            values_list = []
            for day, _label in DAY_SELECTION:
                for period, start, end in periods:
                    key = (day, str(period))
                    if key in existing:
                        continue
                    values_list.append({
                        'schedule_id': schedule.id,
                        'day': day,
                        'day_order': day_orders[day],
                        'period': str(period),
                        'start_time': start,
                        'end_time': end,
                    })
            if values_list:
                Slot.create(values_list)

    def _auto_assign_subjects_if_empty(self):
        Subject = self.env['enroll.subject']
        for schedule in self:
            if not schedule.slot_ids or any(schedule.slot_ids.mapped('subject_id')):
                continue
            subject_count = Subject.search_count([
                ('year_level', '=', schedule.year_level),
                ('active', '=', True),
            ])
            # Do not block class creation if the timetable has too few slots;
            # the explicit Auto Assign action reports the capacity issue.
            if subject_count <= len(schedule.slot_ids):
                schedule.action_auto_assign_subjects()
        return True

    def _class_specific_subject_order(self, subjects):
        """Return a deterministic subject permutation unique per class where possible.

        For four subjects this provides 24 distinct priorities before a pattern
        repeats, rather than repeating after only four classes as a simple
        rotation would.
        """
        subjects = list(subjects)
        if len(subjects) < 2 or not self.classroom_id:
            return self.env['enroll.subject'].browse([subject.id for subject in subjects])

        rank = (self.classroom_id.id - 1) % factorial(len(subjects))
        remaining = subjects[:]
        ordered_ids = []
        while remaining:
            block = factorial(len(remaining) - 1)
            index, rank = divmod(rank, block) if block else (0, 0)
            ordered_ids.append(remaining.pop(index).id)
        return self.env['enroll.subject'].browse(ordered_ids)

    def _choose_subject_for_slot(self, subjects, usage_counts, used_today, priority=None):
        """Choose a least-used subject, avoiding a duplicate within one day when possible."""
        candidates = subjects.filtered(lambda subject: subject not in used_today)
        if not candidates:
            candidates = subjects
        if not candidates:
            return self.env['enroll.subject']
        return min(
            candidates,
            key=lambda subject: (
                usage_counts.get(subject.id, 0),
                (priority or {}).get(subject.id, 9999),
                subject.code or '',
                subject.id,
            ),
        )

    def action_assign_unassigned_subjects(self):
        """Fill empty timetable periods, repeating subjects evenly when necessary."""
        Subject = self.env['enroll.subject']
        for schedule in self:
            slots = schedule.slot_ids.sorted(
                key=lambda slot: (slot.day_order, int(slot.period), slot.id)
            )
            # Clear assignments that are no longer valid for this year.
            for slot in slots:
                if slot.subject_id and (
                    not slot.subject_id.active
                    or slot.subject_id.year_level != schedule.year_level
                ):
                    slot.subject_id = False

            subjects = Subject.search([
                ('year_level', '=', schedule.year_level),
                ('active', '=', True),
            ], order='code, id')
            if not subjects:
                continue
            # Each class starts with a different subject priority, so parallel
            # classes in the same shift do not receive identical subject order.
            subjects = schedule._class_specific_subject_order(subjects)
            priority = {subject.id: index for index, subject in enumerate(subjects)}

            usage_counts = {subject.id: 0 for subject in subjects}
            for slot in slots.filtered(lambda item: item.subject_id):
                usage_counts[slot.subject_id.id] = usage_counts.get(slot.subject_id.id, 0) + 1

            for slot in slots.filtered(lambda item: not item.subject_id):
                used_today = slots.filtered(
                    lambda other: other.day == slot.day
                    and other.id != slot.id
                    and other.subject_id
                ).mapped('subject_id')
                subject = schedule._choose_subject_for_slot(
                    subjects, usage_counts, used_today, priority
                )
                if subject:
                    slot.subject_id = subject
                    usage_counts[subject.id] = usage_counts.get(subject.id, 0) + 1
        return True

    def action_auto_assign_subjects(self):
        """Assign every period Monday-Friday, balancing repeated subjects across the week."""
        Subject = self.env['enroll.subject']
        for schedule in self:
            subjects = Subject.search([
                ('year_level', '=', schedule.year_level),
                ('active', '=', True),
            ], order='code, id')
            slots = schedule.slot_ids.sorted(
                key=lambda slot: (slot.day_order, int(slot.period), slot.id)
            )
            if len(subjects) > len(slots):
                raise UserError(
                    'This timetable has %s slots but %s active subjects. '
                    'Add more timetable periods before assigning every subject.'
                    % (len(slots), len(subjects))
                )
            for slot in slots:
                slot.subject_id = False
            if not subjects:
                continue

            subjects = schedule._class_specific_subject_order(subjects)
            priority = {subject.id: index for index, subject in enumerate(subjects)}
            usage_counts = {subject.id: 0 for subject in subjects}
            # Fill chronologically by day and period. With four subjects and ten
            # weekly slots, this repeats subjects evenly and fills Friday Period 2.
            for slot in slots:
                used_today = slots.filtered(
                    lambda other: other.day == slot.day
                    and other.id != slot.id
                    and other.subject_id
                ).mapped('subject_id')
                subject = schedule._choose_subject_for_slot(
                    subjects, usage_counts, used_today, priority
                )
                if subject:
                    slot.subject_id = subject
                    usage_counts[subject.id] = usage_counts.get(subject.id, 0) + 1
        return True


class EnrollmentScheduleSlot(models.Model):
    _name = 'enroll.schedule.slot'
    _description = 'Class Timetable Slot'
    _order = 'day_order, start_time, period, id'

    schedule_id = fields.Many2one(
        'enroll.schedule', string='Schedule', required=True, ondelete='cascade',
    )
    year_level = fields.Selection(related='schedule_id.year_level', store=True, readonly=True)
    shift = fields.Selection(related='schedule_id.shift', store=True, readonly=True)
    day = fields.Selection(DAY_SELECTION, required=True)
    day_order = fields.Integer(compute='_compute_day_order', store=True)
    period = fields.Selection([('1', 'Period 1'), ('2', 'Period 2')], required=True)
    start_time = fields.Float(required=True, default=8.0)
    end_time = fields.Float(required=True, default=10.0)
    subject_id = fields.Many2one(
        'enroll.subject', string='Subject', ondelete='restrict',
        domain="[('year_level', '=', year_level), ('active', '=', True)]",
    )
    room = fields.Char(string='Room')
    name = fields.Char(compute='_compute_name', store=True)

    _sql_constraints = [
        (
            'unique_schedule_day_period',
            'unique(schedule_id, day, period)',
            'A timeslot already exists for this schedule and period.',
        ),
    ]

    @api.depends('day')
    def _compute_day_order(self):
        day_order = {day: index for index, (day, _label) in enumerate(DAY_SELECTION, 1)}
        for slot in self:
            slot.day_order = day_order.get(slot.day, 0)

    @api.depends('schedule_id.name', 'day', 'period', 'start_time', 'end_time')
    def _compute_name(self):
        day_names = dict(DAY_SELECTION)
        period_names = {'1': 'Period 1', '2': 'Period 2'}

        def fmt(value):
            total_minutes = int(round((value or 0.0) * 60))
            return '%02d:%02d' % (total_minutes // 60, total_minutes % 60)

        for slot in self:
            slot.name = '%s - %s - %s (%s-%s)' % (
                slot.schedule_id.name or '',
                day_names.get(slot.day, ''),
                period_names.get(slot.period, ''),
                fmt(slot.start_time), fmt(slot.end_time),
            )

    @api.constrains('subject_id')
    def _check_subject_not_changed_for_active_enrollments(self):
        EnrollmentLine = self.env['enroll.enrollment.line']
        for slot in self:
            lines = EnrollmentLine.search([
                ('schedule_slot_id', 'in', [slot.id]),
                ('enrollment_id.status', 'in', ['submitted', 'approved', 'enrolled']),
            ])
            if lines and any(line.subject_id != slot.subject_id for line in lines):
                raise ValidationError(
                    'This timetable slot is used by an active student enrollment. '
                    'Do not change its subject until those enrollments are completed.'
                )

    @api.constrains('subject_id', 'schedule_id', 'year_level')
    def _check_subject_year(self):
        for slot in self:
            if slot.subject_id and slot.subject_id.year_level != slot.year_level:
                raise ValidationError(
                    'The selected subject must belong to the same year as the class timetable.'
                )

    @api.constrains('start_time', 'end_time', 'day', 'schedule_id')
    def _check_time_overlap(self):
        for slot in self:
            if slot.start_time < 0 or slot.end_time > 24 or slot.start_time >= slot.end_time:
                raise ValidationError('A timetable slot must have a valid start and end time.')
            overlapping = self.search([
                ('id', '!=', slot.id),
                ('schedule_id', '=', slot.schedule_id.id),
                ('day', '=', slot.day),
                ('start_time', '<', slot.end_time),
                ('end_time', '>', slot.start_time),
            ], limit=1)
            if overlapping:
                raise ValidationError(
                    'This time overlaps with another period on the same day. '
                    'Adjust the start/end times so subjects do not overlap.'
                )

            # A timetable edit must not introduce a conflict for a student who
            # is already taking this class alongside another active enrollment.
            EnrollmentLine = self.env['enroll.enrollment.line']
            active_lines = EnrollmentLine.search([
                ('schedule_slot_id', 'in', [slot.id]),
                ('enrollment_id.status', 'in', ['submitted', 'approved', 'enrolled']),
            ])
            for line in active_lines:
                other_enrollments = self.env['enroll.enrollment'].search([
                    ('id', '!=', line.enrollment_id.id),
                    ('student_id', '=', line.enrollment_id.student_id.id),
                    ('status', 'in', ['submitted', 'approved', 'enrolled']),
                ])
                other_slots = other_enrollments.mapped('line_ids.schedule_slot_id').filtered(
                    lambda other_slot: other_slot.day == slot.day
                )
                if any(
                    slot.start_time < other_slot.end_time
                    and slot.end_time > other_slot.start_time
                    for other_slot in other_slots
                ):
                    raise ValidationError(
                        'Changing this period would overlap with another active class '
                        'for a student already enrolled in both classes.'
                    )
