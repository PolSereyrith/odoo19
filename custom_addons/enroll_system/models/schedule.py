from collections import defaultdict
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
    major_id = fields.Many2one(related='classroom_id.major_id', store=True, readonly=True)
    active = fields.Boolean(default=True)
    slot_ids = fields.One2many(
        'enroll.schedule.slot', 'schedule_id', string='Timetable Slots',
    )
    slot_count = fields.Integer(string='Periods', compute='_compute_schedule_summary')
    assigned_subject_count = fields.Integer(string='Subjects', compute='_compute_schedule_summary')
    assigned_teacher_count = fields.Integer(string='Teachers', compute='_compute_schedule_summary')

    @api.depends('slot_ids', 'slot_ids.subject_id', 'slot_ids.teacher_id')
    def _compute_schedule_summary(self):
        for schedule in self:
            schedule.slot_count = len(schedule.slot_ids)
            schedule.assigned_subject_count = len(schedule.slot_ids.mapped('subject_id'))
            schedule.assigned_teacher_count = len(schedule.slot_ids.mapped('teacher_id'))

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
            subject_domain = [('year_level', '=', schedule.year_level), ('active', '=', True)]
            if schedule.major_id:
                subject_domain.append(('major_id', '=', schedule.major_id.id))
            subject_count = Subject.search_count(subject_domain)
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

    def _assign_teachers_to_slots(self, slots=None):
        """Assign one qualified, available teacher to each subject in a schedule.

        A teacher is kept consistent for repeated occurrences of the same subject
        in this class/shift. Existing assignments in other classes and shifts are
        treated as busy periods, so a teacher is never double-booked.
        """
        Slot = self.env['enroll.schedule.slot']
        Teacher = self.env['school.teacher']
        for schedule in self:
            schedule_slots = (slots or schedule.slot_ids).filtered(
                lambda slot: slot.schedule_id == schedule and slot.subject_id
            )
            if not schedule_slots:
                continue

            days = list(set(schedule_slots.mapped('day')))
            teachers = Teacher.search([('active', '=', True)])
            if not teachers:
                continue

            # Existing timetable assignments outside this schedule reserve their
            # teacher for the matching day/time, including the other class shifts.
            external_busy = Slot.search([
                ('schedule_id', '!=', schedule.id),
                ('teacher_id', 'in', teachers.ids),
                ('day', 'in', days),
            ])
            workload = defaultdict(int)
            for busy_slot in external_busy:
                workload[busy_slot.teacher_id.id] += 1

            # Account for teacher assignments already present in this schedule.
            assigned_in_schedule = defaultdict(list)
            for assigned_slot in schedule_slots.filtered('teacher_id'):
                assigned_in_schedule[assigned_slot.teacher_id.id].append(assigned_slot)
                workload[assigned_slot.teacher_id.id] += 1

            subject_ids = list(dict.fromkeys(schedule_slots.mapped('subject_id').ids))
            for subject_id in subject_ids:
                subject_slots = schedule_slots.filtered(
                    lambda slot: slot.subject_id.id == subject_id
                ).sorted(key=lambda slot: (slot.day_order, slot.start_time, slot.id))
                missing_slots = subject_slots.filtered(lambda slot: not slot.teacher_id)
                if not missing_slots:
                    continue

                existing_teachers = subject_slots.mapped('teacher_id')
                if len(existing_teachers) > 1:
                    # Preserve the constraint's existing consistency rule rather
                    # than silently changing a partially conflicting assignment.
                    continue

                subject = subject_slots[0].subject_id
                if existing_teachers:
                    candidates = existing_teachers.filtered('active')
                else:
                    candidates = teachers.filtered(
                        lambda teacher: (
                            not teacher.specialization_subject_ids
                            or subject in teacher.specialization_subject_ids
                        )
                    ).sorted(key=lambda teacher: (workload[teacher.id], teacher.id))

                selected_teacher = False
                for teacher in candidates:
                    busy_slots = external_busy.filtered(
                        lambda slot: slot.teacher_id == teacher
                    )
                    already_assigned = assigned_in_schedule[teacher.id]
                    has_conflict = any(
                        other.day == target.day
                        and target.start_time < other.end_time
                        and target.end_time > other.start_time
                        for target in missing_slots
                        for other in (list(busy_slots) + already_assigned)
                        if other.id not in missing_slots.ids
                    )
                    if not has_conflict:
                        selected_teacher = teacher
                        break

                if not selected_teacher:
                    # Keep the subject assignment even when no qualified,
                    # non-overlapping teacher is currently available.
                    continue

                for slot in missing_slots:
                    slot.write({'teacher_id': selected_teacher.id})
                    assigned_in_schedule[selected_teacher.id].append(slot)
                    workload[selected_teacher.id] += 1
        return True

    def action_assign_unassigned_subjects(self):
        """Fill empty periods while avoiding same-day repeats across class shifts."""
        Subject = self.env['enroll.subject']
        Slot = self.env['enroll.schedule.slot']
        for schedule in self:
            slots = schedule.slot_ids.sorted(
                key=lambda slot: (slot.day_order, int(slot.period), slot.id)
            )
            # Clear assignments that are no longer valid for this year or major.
            for slot in slots:
                if slot.subject_id and (
                    not slot.subject_id.active
                    or slot.subject_id.year_level != schedule.year_level
                    or (schedule.major_id and slot.subject_id.major_id != schedule.major_id)
                ):
                    slot.write({'subject_id': False, 'teacher_id': False})

            subject_domain = [('year_level', '=', schedule.year_level), ('active', '=', True)]
            if schedule.major_id:
                subject_domain.append(('major_id', '=', schedule.major_id.id))
            subjects = Subject.search(subject_domain, order='major_id, code, id')
            if not subjects:
                continue

            other_shift_slots = Slot.search([
                ('schedule_id.classroom_id', '=', schedule.classroom_id.id),
                ('schedule_id', '!=', schedule.id),
                ('day', 'in', list(set(slots.mapped('day')))),
                ('subject_id', '!=', False),
            ]) if schedule.classroom_id else Slot.browse()
            used_by_day = defaultdict(set)
            usage_counts = {subject.id: 0 for subject in subjects}
            for other_slot in other_shift_slots:
                used_by_day[other_slot.day].add(other_slot.subject_id.id)
                if other_slot.subject_id.id in usage_counts:
                    usage_counts[other_slot.subject_id.id] += 1
            for existing_slot in slots.filtered('subject_id'):
                used_by_day[existing_slot.day].add(existing_slot.subject_id.id)
                usage_counts[existing_slot.subject_id.id] = usage_counts.get(existing_slot.subject_id.id, 0) + 1

            subjects = schedule._class_specific_subject_order(subjects)
            priority = {subject.id: index for index, subject in enumerate(subjects)}
            for slot in slots.filtered(lambda item: not item.subject_id):
                subject = schedule._choose_subject_for_slot(
                    subjects, usage_counts, used_by_day[slot.day], priority
                )
                if subject:
                    slot.subject_id = subject
                    used_by_day[slot.day].add(subject.id)
                    usage_counts[subject.id] = usage_counts.get(subject.id, 0) + 1

            schedule._assign_teachers_to_slots(slots)
        return True

    def action_auto_assign_subjects(self):
        """Assign subjects and non-overlapping teachers across the weekly timetable."""
        Subject = self.env['enroll.subject']
        Slot = self.env['enroll.schedule.slot']
        EnrollmentLine = self.env['enroll.enrollment.line']
        for schedule in self:
            subject_domain = [('year_level', '=', schedule.year_level), ('active', '=', True)]
            if schedule.major_id:
                subject_domain.append(('major_id', '=', schedule.major_id.id))
            subjects = Subject.search(subject_domain, order='major_id, code, id')
            slots = schedule.slot_ids.sorted(
                key=lambda slot: (slot.day_order, int(slot.period), slot.id)
            )
            if len(subjects) > len(slots):
                raise UserError(
                    'This timetable has %s slots but %s active subjects. '
                    'Add more timetable periods before assigning every subject.'
                    % (len(slots), len(subjects))
                )

            # Keep subjects already used by active enrollments: those periods are
            # protected by the enrollment constraints and must not be reassigned.
            locked_lines = EnrollmentLine.search([
                ('schedule_slot_id', 'in', slots.ids),
                ('enrollment_id.status', 'in', ['submitted', 'approved', 'enrolled']),
            ])
            locked_slot_ids = set(locked_lines.mapped('schedule_slot_id').ids)

            other_shift_slots = Slot.search([
                ('schedule_id.classroom_id', '=', schedule.classroom_id.id),
                ('schedule_id', '!=', schedule.id),
                ('day', 'in', list(set(slots.mapped('day')))),
                ('subject_id', '!=', False),
            ]) if schedule.classroom_id else Slot.browse()
            used_by_day = defaultdict(set)
            usage_counts = {subject.id: 0 for subject in subjects}
            for other_slot in other_shift_slots:
                used_by_day[other_slot.day].add(other_slot.subject_id.id)
                if other_slot.subject_id.id in usage_counts:
                    usage_counts[other_slot.subject_id.id] += 1

            for slot in slots.filtered(lambda item: item.id in locked_slot_ids and item.subject_id):
                used_by_day[slot.day].add(slot.subject_id.id)
                usage_counts[slot.subject_id.id] = usage_counts.get(slot.subject_id.id, 0) + 1

            subjects = schedule._class_specific_subject_order(subjects)
            priority = {subject.id: index for index, subject in enumerate(subjects)}
            planned_subjects = {}
            for slot in slots:
                if slot.id in locked_slot_ids and slot.subject_id:
                    planned_subjects[slot.id] = slot.subject_id
                    continue
                subject = schedule._choose_subject_for_slot(
                    subjects, usage_counts, used_by_day[slot.day], priority
                ) if subjects else Subject.browse()
                planned_subjects[slot.id] = subject
                if subject:
                    used_by_day[slot.day].add(subject.id)
                    usage_counts[subject.id] = usage_counts.get(subject.id, 0) + 1

            # Clear only this shift's teacher assignments before rebuilding them;
            # schedules in other shifts/classes remain untouched and stay reserved.
            for slot in slots.filtered('teacher_id'):
                slot.write({'teacher_id': False})

            for slot in slots:
                subject = planned_subjects.get(slot.id)
                desired_subject_id = subject.id if subject else False
                if slot.subject_id.id != desired_subject_id:
                    slot.write({'subject_id': desired_subject_id})

            schedule._assign_teachers_to_slots(slots)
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
    major_id = fields.Many2one(related='schedule_id.major_id', store=True, readonly=True, index=True)
    subject_major_id = fields.Many2one(related='subject_id.major_id', store=True, readonly=True, index=True)
    available_subject_ids = fields.Many2many(
        'enroll.subject', compute='_compute_available_subject_ids',
        string='Available Subjects',
    )
    day = fields.Selection(DAY_SELECTION, required=True)
    day_order = fields.Integer(compute='_compute_day_order', store=True)
    period = fields.Selection([('1', 'Period 1'), ('2', 'Period 2')], required=True)
    start_time = fields.Float(required=True, default=8.0)
    end_time = fields.Float(required=True, default=10.0)
    subject_id = fields.Many2one(
        'enroll.subject', string='Subject', ondelete='restrict',
        domain="[('id', 'in', available_subject_ids)]",
    )
    room = fields.Char(string='Room')
    teacher_id = fields.Many2one(
        'school.teacher', string='Teacher', ondelete='set null',
        domain="['|', ('specialization_subject_ids', '=', False), ('specialization_subject_ids', 'in', [subject_id])]",
    )
    name = fields.Char(compute='_compute_name', store=True)
    subject_student_count = fields.Integer(
        string='Enrolled Students', compute='_compute_subject_attendance_summary',
    )
    today_attendance_count = fields.Integer(
        string="Today's Attendance", compute='_compute_subject_attendance_summary',
    )
    today_present_count = fields.Integer(
        string='Present Today', compute='_compute_subject_attendance_summary',
    )

    @api.depends('subject_id', 'schedule_id.classroom_id', 'schedule_id.shift')
    def _compute_subject_attendance_summary(self):
        Snapshot = self.env['school.student.subject']
        Attendance = self.env['school.attendance']
        today = fields.Date.context_today(self)
        for slot in self:
            slot.subject_student_count = 0
            slot.today_attendance_count = 0
            slot.today_present_count = 0
            if not slot.subject_id or not slot.schedule_id.classroom_id:
                continue
            snapshots = Snapshot.search([
                ('active', '=', True),
                ('enroll_subject_id', '=', slot.subject_id.id),
                ('class_id', '=', slot.schedule_id.classroom_id.id),
                ('shift', '=', slot.shift),
                ('student_id.active', '=', True),
                ('student_id.status', '=', 'active'),
                ('enrollment_id.status', 'in', ['approved', 'enrolled']),
            ])
            slot.subject_student_count = len(set(snapshots.mapped('student_id').ids))
            if snapshots:
                today_records = Attendance.search([
                    ('student_subject_id', 'in', snapshots.ids),
                    ('date', '=', today),
                ])
                slot.today_attendance_count = len(today_records)
                slot.today_present_count = len(today_records.filtered(lambda item: item.status == 'present'))

    @api.depends('year_level', 'major_id')
    def _compute_available_subject_ids(self):
        Subject = self.env['enroll.subject']
        for slot in self:
            domain = [('year_level', '=', slot.year_level), ('active', '=', True)]
            if slot.major_id:
                domain.append(('major_id', '=', slot.major_id.id))
            slot.available_subject_ids = Subject.search(domain)

    def action_view_subject_attendance(self):
        self.ensure_one()
        if not self.subject_id or not self.schedule_id.classroom_id:
            raise UserError('Assign a subject and classroom before opening attendance.')

        # Prepare one attendance row for every active enrolled subject in this
        # class/shift before applying the selected-subject domain below.
        self.schedule_id.classroom_id.with_context(
            attendance_shift=self.shift
        ).action_prepare_shift_attendance()

        return {
            'type': 'ir.actions.act_window',
            'name': '%s Attendance' % self.subject_id.display_name,
            'res_model': 'school.attendance',
            'view_mode': 'list,form',
            'search_view_id': self.env.ref(
                'enroll_system.view_school_attendance_search_academic'
            ).id,
            'domain': [
                ('class_id', '=', self.schedule_id.classroom_id.id),
                ('shift', '=', self.shift),
                ('student_subject_id.enroll_subject_id', '=', self.subject_id.id),
            ],
            'context': {
                'search_default_group_by_date': 1,
                'default_class_id': self.schedule_id.classroom_id.id,
                'default_shift': self.shift,
            },
        }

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

    @api.depends('shift', 'day', 'period', 'start_time', 'end_time')
    def _compute_name(self):
        shift_names = dict(SHIFT_SELECTION)
        day_names = dict(DAY_SELECTION)
        period_names = {'1': 'Period 1', '2': 'Period 2'}

        def fmt(value):
            total_minutes = int(round((value or 0.0) * 60))
            return '%02d:%02d' % (total_minutes // 60, total_minutes % 60)

        for slot in self:
            # The class is already identified in the enrollment's Class Placement.
            # Keep the timetable label focused on the shift, day, period, and time.
            slot.name = '%s - %s - %s (%s-%s)' % (
                shift_names.get(slot.shift, ''),
                day_names.get(slot.day, ''),
                period_names.get(slot.period, ''),
                fmt(slot.start_time), fmt(slot.end_time),
            )

    def init(self):
        """Migrate stored timetable labels and transcript snapshots on upgrade."""
        self.env.cr.execute("""
            UPDATE enroll_schedule_slot AS slot
               SET name = SUBSTRING(
                   slot.name FROM CHAR_LENGTH(classroom.name) + 4
               )
              FROM enroll_schedule AS schedule
              JOIN school_classroom AS classroom
                ON classroom.id = schedule.classroom_id
             WHERE slot.schedule_id = schedule.id
               AND slot.name IS NOT NULL
               AND LEFT(slot.name, CHAR_LENGTH(classroom.name) + 3)
                   = classroom.name || ' - '
        """)
        # Transcript schedule snapshots are stored in school_system. Strip the
        # class prefix from every schedule line, but keep the teacher suffix.
        # Matching the related class name makes this migration safe on repeated upgrades.
        self.env.cr.execute("""
            UPDATE school_student_subject AS subject
               SET schedule_display = REPLACE(
                   subject.schedule_display,
                   classroom.name || ' - ',
                   ''
               )
              FROM school_classroom AS classroom
             WHERE subject.class_id = classroom.id
               AND subject.schedule_display IS NOT NULL
               AND subject.schedule_display LIKE '%' || classroom.name || ' - %'
        """)

    @api.constrains('subject_id', 'teacher_id', 'schedule_id')
    def _check_consistent_subject_teacher(self):
        for slot in self.filtered(lambda item: item.subject_id and item.teacher_id):
            other_slots = self.search([
                ('id', '!=', slot.id),
                ('schedule_id', '=', slot.schedule_id.id),
                ('subject_id', '=', slot.subject_id.id),
                ('teacher_id', '!=', False),
            ])
            if other_slots.filtered(lambda other: other.teacher_id != slot.teacher_id):
                raise ValidationError(
                    'A subject must have one consistent teacher within the same classroom shift schedule.'
                )

    @api.constrains('subject_id', 'teacher_id')
    def _check_teacher_specialization(self):
        for slot in self:
            teacher = slot.teacher_id
            if teacher and teacher.specialization_subject_ids and slot.subject_id not in teacher.specialization_subject_ids:
                raise ValidationError('The selected teacher is not specialized in this subject.')

    @api.constrains('teacher_id', 'day', 'start_time', 'end_time', 'schedule_id')
    def _check_teacher_time_overlap(self):
        for slot in self.filtered('teacher_id'):
            overlapping = self.search([
                ('id', '!=', slot.id),
                ('teacher_id', '=', slot.teacher_id.id),
                ('day', '=', slot.day),
                ('start_time', '<', slot.end_time),
                ('end_time', '>', slot.start_time),
            ], limit=1)
            if overlapping:
                raise ValidationError(
                    'This teacher is already assigned to another class or shift '
                    'during an overlapping period on the same day.'
                )

    @api.constrains('subject_id', 'schedule_id')
    def _check_subject_major(self):
        for slot in self:
            if slot.subject_id and slot.major_id and slot.subject_id.major_id != slot.major_id:
                raise ValidationError(
                    'The timetable subject must belong to the classroom Major.'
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
