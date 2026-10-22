from odoo import api, fields, models


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Year Level',
        default='1',
        required=True,
    )
    schedule_ids = fields.One2many(
        'enroll.schedule', 'classroom_id', string='Class Timetables',
    )

    @api.model_create_multi
    def create(self, vals_list):
        classrooms = super().create(vals_list)
        classrooms._ensure_class_schedules()
        return classrooms

    def write(self, vals):
        result = super().write(vals)
        if 'year_level' in vals:
            for classroom in self:
                classroom.schedule_ids.write({'year_level': classroom.year_level})
                for schedule in classroom.schedule_ids:
                    schedule.action_auto_assign_subjects()
        return result

    def _ensure_class_schedules(self):
        Schedule = self.env['enroll.schedule']
        for classroom in self:
            for shift in ('morning', 'afternoon', 'night'):
                schedule = Schedule.search([
                    ('classroom_id', '=', classroom.id),
                    ('shift', '=', shift),
                ], limit=1)
                if not schedule:
                    schedule = Schedule.create({
                        'classroom_id': classroom.id,
                        'year_level': classroom.year_level,
                        'shift': shift,
                    })
                else:
                    schedule._ensure_slots()
                    schedule.action_assign_unassigned_subjects()
        return True

    def action_generate_class_schedules(self):
        self._ensure_class_schedules()
        for classroom in self:
            for schedule in classroom.schedule_ids:
                schedule.action_assign_unassigned_subjects()
        return True
