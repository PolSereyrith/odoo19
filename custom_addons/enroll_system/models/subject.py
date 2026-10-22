from odoo import api, fields, models


class EnrollmentSubject(models.Model):
    _name = 'enroll.subject'
    _description = 'Subject'
    _rec_name = 'name'
    _order = 'year_level, code, name'

    name = fields.Char(string='Subject Name', required=True)
    code = fields.Char(string='Subject Code', required=True, copy=False)
    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Available Year', required=True,
    )
    description = fields.Text(string='Description')
    active = fields.Boolean(string='Active', default=True)

    @api.model_create_multi
    def create(self, vals_list):
        subjects = super().create(vals_list)
        subjects._refresh_class_timetables(subjects.mapped('year_level'))
        return subjects

    def write(self, vals):
        old_year_levels = self.mapped('year_level')
        result = super().write(vals)
        if {'year_level', 'active', 'code', 'name'}.intersection(vals):
            self._refresh_class_timetables(old_year_levels + self.mapped('year_level'))
        return result

    def _refresh_class_timetables(self, year_levels):
        if not year_levels:
            return
        schedules = self.env['enroll.schedule'].search([
            ('classroom_id', '!=', False),
            ('year_level', 'in', list(set(year_levels))),
        ])
        for schedule in schedules:
            subject_count = self.env['enroll.subject'].search_count([
                ('year_level', '=', schedule.year_level),
                ('active', '=', True),
            ])
            if subject_count <= len(schedule.slot_ids):
                schedule.action_assign_unassigned_subjects()
