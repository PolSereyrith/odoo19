from odoo import api, fields, models
from odoo.exceptions import ValidationError

class EnrollmentSchedule(models.Model):
    _name = 'enroll.schedule'
    _description = 'Study Schedule'
    _rec_name = 'name'
    _order = 'year_level, shift_order'

    name = fields.Char(
        string='Schedule',
        compute='_compute_name',
        store=True,
    )

    year_level = fields.Selection(
        [
            ('1', 'Year 1'),
            ('2', 'Year 2'),
            ('3', 'Year 3'),
            ('4', 'Year 4'),
        ],
        string='Year',
        required=True,
        readonly=True,
    )

    shift = fields.Selection(
        [
            ('morning', 'Morning'),
            ('afternoon', 'Afternoon'),
            ('night', 'Night'),
        ],
        string='Shift',
        required=True,
        readonly=True,
    )

    shift_order = fields.Integer(
        string='Shift Order',
        compute='_compute_shift_order',
        store=True,
        readonly=True,
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    slot_ids = fields.One2many(
        'enroll.schedule.slot',
        'schedule_id',
        string='Timeslots',
    )

    _sql_constraints = [
        (
            'unique_year_shift',
            'unique(year_level, shift)',
            'A schedule already exists for this year and shift.',
        ),
    ]

    @api.depends('year_level', 'shift')
    def _compute_name(self):
        year_names = {
            '1': 'Year 1',
            '2': 'Year 2',
            '3': 'Year 3',
            '4': 'Year 4',
        }

        shift_names = {
            'morning': 'Morning',
            'afternoon': 'Afternoon',
            'night': 'Night',
        }

        for schedule in self:
            year = year_names.get(schedule.year_level, '')
            shift = shift_names.get(schedule.shift, '')
            schedule.name = f'{year} - {shift}'

    @api.depends('shift')
    def _compute_shift_order(self):
        shift_orders = {
            'morning': 1,
            'afternoon': 2,
            'night': 3,
        }

        for schedule in self:
            schedule.shift_order = shift_orders.get(
                schedule.shift,
                99,
            )


    class EnrollmentScheduleSlot(models.Model):
        _name = 'enroll.schedule.slot'
        _description = 'Study Schedule Timeslot'
        _order = 'day_order, period'

        schedule_id = fields.Many2one(
            'enroll.schedule',
            string='Schedule',
            required=True,
            ondelete='cascade',
            readonly=True,
        )

        year_level = fields.Selection(
            related='schedule_id.year_level',
            string='Year',
            store=True,
            readonly=True,
        )

        shift = fields.Selection(
            related='schedule_id.shift',
            string='Shift',
            store=True,
            readonly=True,
        )

        day = fields.Selection(
            [
                ('monday', 'Monday'),
                ('tuesday', 'Tuesday'),
                ('wednesday', 'Wednesday'),
                ('thursday', 'Thursday'),
                ('friday', 'Friday'),
            ],
            string='Day',
            required=True,
            readonly=True,
        )

        day_order = fields.Integer(
            string='Day Order',
            readonly=True,
        )

        period = fields.Selection(
            [
                ('1', 'Period 1'),
                ('2', 'Period 2'),
            ],
            string='Period',
            required=True,
            readonly=True,
        )

        start_time = fields.Float(
            string='Start Time',
            required=True,
            readonly=True,
        )

        end_time = fields.Float(
            string='End Time',
            required=True,
            readonly=True,
        )

        subject_id = fields.Many2one(
            'enroll.subject',
            string='Subject',
            ondelete='restrict',
            domain="[('year_level', '=', year_level), ('active', '=', True)]",
        )

        room = fields.Char(
            string='Room',
            readonly=True,
        )

        _sql_constraints = [
            (
                'unique_schedule_day_period',
                'unique(schedule_id, day, period)',
                'A timeslot already exists for this schedule.',
            ),
        ]

        @api.constrains('subject_id')
        def _check_subject_year(self):
            for slot in self:
                if not slot.subject_id or not slot.year_level:
                    continue

                if slot.subject_id.year_level != slot.year_level:
                    raise ValidationError(
                        'The selected subject must belong to the same year as the schedule.'
                    )

        name = fields.Char(
            string='Schedule',
            compute='_compute_name',
            store=True,
        )

        @api.depends(
            'schedule_id',
            'day',
            'period',
            'start_time',
            'end_time',
        )
        def _compute_name(self):
            day_names = {
                'monday': 'Monday',
                'tuesday': 'Tuesday',
                'wednesday': 'Wednesday',
                'thursday': 'Thursday',
                'friday': 'Friday',
            }

            period_names = {
                '1': 'Period 1',
                '2': 'Period 2',
            }

            for slot in self:
                day = day_names.get(slot.day, '')
                period = period_names.get(slot.period, '')

                def format_time(value):
                    hours = int(value)
                    minutes = int(round((value - hours) * 60))
                    return f'{hours:02d}:{minutes:02d}'

                start = format_time(slot.start_time)
                end = format_time(slot.end_time)

                if slot.schedule_id:
                    slot.name = (
                        f'{slot.schedule_id.name} - '
                        f'{day} - {period} '
                        f'({start} - {end})'
                    )
                else:
                    slot.name = f'{day} - {period} ({start} - {end})'