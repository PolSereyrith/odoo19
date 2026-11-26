from odoo import api, fields, models


class EnrollmentSubject(models.Model):
    _name = 'enroll.subject'
    _description = 'Subject'
    _rec_name = 'name'
    _order = 'major_id, year_level, code, name'

    name = fields.Char(string='Subject Name', required=True)
    code = fields.Char(string='Subject Code', required=True, copy=False)
    year_level = fields.Selection(
        [('1', 'Year 1'), ('2', 'Year 2'), ('3', 'Year 3'), ('4', 'Year 4')],
        string='Available Year',
        required=True,
        default='1',
        help=(
            'Defaults to Year 1 when a subject is created from the general subject catalogue. '
            'The Year 1–4 curriculum tabs on a Major set the matching year automatically.'
        ),
    )
    description = fields.Text(string='Description')
    active = fields.Boolean(string='Active', default=True)

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for subject in self:
            # Keep subject labels focused on the subject itself. The major is
            # already represented by the classroom/timetable context.
            subject.display_name = subject.name or subject.code or 'Subject'

    @api.model_create_multi
    def create(self, vals_list):
        # Inline creation from a Major's Year 1–4 curriculum tabs must use
        # that tab's year. The model-level default ('1') can otherwise win
        # when the web client prepares editable One2many rows.
        curriculum_year = (
            self.env.context.get('curriculum_year')
            or self.env.context.get('default_year_level')
        )
        if curriculum_year in ('1', '2', '3', '4'):
            vals_list = [
                ({**vals, 'year_level': curriculum_year} if not vals.get('year_level') else vals)
                for vals in vals_list
            ]

        subjects = super().create(vals_list)
        subjects._refresh_class_timetables(subjects.mapped('year_level'))
        subjects._sync_enrolled_students()
        return subjects

    def write(self, vals):
        old_year_levels = self.mapped('year_level')
        old_major_ids = self.mapped('major_id').ids
        result = super().write(vals)
        if {'year_level', 'active', 'code', 'name', 'major_id'}.intersection(vals):
            self._refresh_class_timetables(old_year_levels + self.mapped('year_level'))
            self._sync_enrolled_students(
                extra_major_ids=old_major_ids,
                extra_year_levels=old_year_levels,
            )
        return result

    def _sync_enrolled_students(self, extra_major_ids=None, extra_year_levels=None):
        """Refresh active enrollment snapshots when curriculum subjects change."""
        major_ids = set(self.mapped('major_id').ids + (extra_major_ids or []))
        year_levels = set(self.mapped('year_level') + (extra_year_levels or []))
        if not major_ids:
            return True

        domain = [
            ('major_id', 'in', list(major_ids)),
            ('is_makeup', '=', False),
            ('status', 'in', ['approved', 'enrolled', 'completed']),
            ('school_student_id', '!=', False),
        ]
        if year_levels:
            domain.append(('term_id.year_level', 'in', list(year_levels)))

        enrollments = self.env['enroll.enrollment'].sudo().search(domain)
        if enrollments:
            enrollments._sync_subjects_to_school()
        return True

    def _refresh_class_timetables(self, year_levels):
        if not year_levels:
            return
        schedules = self.env['enroll.schedule'].search([
            ('classroom_id', '!=', False),
            ('year_level', 'in', list(set(year_levels))),
        ])
        for schedule in schedules:
            # Unconfigured classrooms must stay empty until a Primary Major is
            # selected; a new catalogue subject must not populate them.
            if not schedule.major_id:
                continue
            domain = [
                ('year_level', '=', schedule.year_level),
                ('active', '=', True),
                ('major_id', '=', schedule.major_id.id),
            ]
            subject_count = self.env['enroll.subject'].search_count(domain)
            if subject_count <= len(schedule.slot_ids):
                schedule.action_assign_unassigned_subjects()
