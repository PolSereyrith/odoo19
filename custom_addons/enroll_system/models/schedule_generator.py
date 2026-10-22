from odoo import api, models


class EnrollmentScheduleGenerator(models.AbstractModel):
    _name = 'enroll.schedule.generator'
    _description = 'Class Timetable Generator'

    @api.model
    def generate_schedules(self):
        """Create per-class timetables instead of shared year/shift templates."""
        self.env['school.classroom'].search([])._ensure_class_schedules()
        return True
