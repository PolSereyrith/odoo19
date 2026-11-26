from odoo import api, fields, models
from markupsafe import Markup, escape

class SchoolStudentSubject(models.Model):
    _name = 'school.student.subject'
    _description = 'Student Subject'
    _rec_name = 'subject_name'
    _order = 'subject_code, subject_name'

    student_id = fields.Many2one(
        'school.student',
        string='Student',
        required=True,
        ondelete='cascade',
    )

    subject_code = fields.Char(
        string='Subject Code',
        required=True,
        readonly=True,
    )

    subject_name = fields.Char(
        string='Subject Name',
        required=True,
        readonly=True,
    )

    term_name = fields.Char(
        string='Academic Term',
        readonly=True,
    )

    schedule_display = fields.Text(
        string='Schedules',
        readonly=True,
    )

    schedule_badges = fields.Html(
        string='Weekly Schedule',
        compute='_compute_schedule_badges',
        readonly=True,
        sanitize=False,
    )

    # Dedicated field used by the student portal list. Keeping a separate field
    # name avoids stale inherited views from continuing to display the legacy
    # text representation after an upgrade.
    profile_schedule_badges = fields.Html(
        string='Weekly Schedule',
        compute='_compute_schedule_badges',
        readonly=True,
        sanitize=False,
    )

    @api.depends('schedule_display', 'shift')
    def _compute_schedule_badges(self):
        shift_labels = dict(self._fields['shift'].selection)
        for subject in self:
            rows = []
            shift_label = (shift_labels.get(subject.shift, '') or '').strip()
            for raw_line in (subject.schedule_display or '').splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue

                # Keep only the slot name before the em dash and teacher name.
                schedule_label = raw_line.split(' — ', 1)[0].strip()
                # Shift is already displayed in its own table column.
                if shift_label:
                    prefix = shift_label + ' - '
                    if schedule_label.casefold().startswith(prefix.casefold()):
                        schedule_label = schedule_label[len(prefix):].strip()

                if not schedule_label:
                    continue
                rows.append(
                    Markup('<div class="o_student_profile_schedule_line">')
                    + Markup('<span class="o_student_profile_schedule_badge">')
                    + escape(schedule_label)
                    + Markup('</span></div>')
                )

            rendered = (
                Markup('<div class="o_student_profile_schedule_badge_list">')
                + Markup('').join(rows)
                + Markup('</div>')
            ) if rows else Markup('')
            subject.schedule_badges = rendered
            subject.profile_schedule_badges = rendered

    # Stored as an integer reference to avoid a dependency cycle: school_system
    # is installed before enroll_system.
    enrollment_id = fields.Integer(string='Enrollment Record ID', readonly=True, index=True)
    enroll_subject_id = fields.Integer(string='Enrollment Subject ID', readonly=True, index=True)
    class_id = fields.Many2one('school.classroom', string='Class', readonly=True, ondelete='set null')
    shift = fields.Selection([('morning', 'Morning'), ('afternoon', 'Afternoon'), ('night', 'Night')], string='Shift', readonly=True)
    is_makeup = fields.Boolean(string='Makeup Subject', default=False, readonly=True, index=True)

    active = fields.Boolean(
        string='Active',
        default=True,
    )