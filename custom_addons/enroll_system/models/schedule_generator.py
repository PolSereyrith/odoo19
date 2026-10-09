from odoo import api, models


class EnrollmentScheduleGenerator(models.AbstractModel):
    _name = 'enroll.schedule.generator'
    _description = 'Study Schedule Generator'

    @api.model
    def generate_schedules(self):
        Schedule = self.env['enroll.schedule']
        Slot = self.env['enroll.schedule.slot']

        shifts = {
            'morning': {
                'periods': [
                    (1, 8.0, 10.0),
                    (2, 10.0, 12.0),
                ],
            },
            'afternoon': {
                'periods': [
                    (1, 13.0, 15.0),
                    (2, 15.0, 17.0),
                ],
            },
            'night': {
                'periods': [
                    (1, 18.0, 20.0),
                    (2, 20.0, 22.0),
                ],
            },
        }

        days = [
            ('monday', 1),
            ('tuesday', 2),
            ('wednesday', 3),
            ('thursday', 4),
            ('friday', 5),
        ]

        for year_level in ['1', '2', '3', '4']:
            for shift, shift_data in shifts.items():

                schedule = Schedule.search(
                    [
                        ('year_level', '=', year_level),
                        ('shift', '=', shift),
                    ],
                    limit=1,
                )

                if not schedule:
                    schedule = Schedule.create({
                        'year_level': year_level,
                        'shift': shift,
                        'active': True,
                    })

                for day, day_order in days:
                    for period, start_time, end_time in shift_data['periods']:

                        existing = Slot.search(
                            [
                                ('schedule_id', '=', schedule.id),
                                ('day', '=', day),
                                ('period', '=', str(period)),
                            ],
                            limit=1,
                        )

                        if existing:
                            continue

                        Slot.create({
                            'schedule_id': schedule.id,
                            'day': day,
                            'day_order': day_order,
                            'period': str(period),
                            'start_time': start_time,
                            'end_time': end_time,
                        })

        return True