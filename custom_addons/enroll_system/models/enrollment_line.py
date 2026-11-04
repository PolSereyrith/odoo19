from odoo import api, fields, models
from odoo.exceptions import ValidationError
from markupsafe import escape, Markup

class EnrollmentSubjectLine(models.Model):
    _name = 'enroll.enrollment.line'
    _description = 'Enrollment Subject Line'
    _order = 'subject_id'

    enrollment_id = fields.Many2one(
        'enroll.enrollment',
        string='Enrollment',
        required=True,
        ondelete='cascade',
    )

    subject_id = fields.Many2one(
        'enroll.subject',
        string='Subject',
        required=False,
        ondelete='restrict',
    )
    schedule_slot_id = fields.Many2many(
        'enroll.schedule.slot',
        'enrollment_line_schedule_rel',
        'line_id',
        'slot_id',
        string='Schedules',
        domain="[('subject_id', '=', subject_id), "
               "('year_level', '=', parent.term_year_level), "
               "('shift', '=', parent.shift), "
               "('schedule_id.classroom_id', '=', parent.class_id)]",
    )

    schedule_display = fields.Text(
        string='Schedule',
        compute='_compute_schedule_display',
        readonly=True,
    )

    schedule_only_display = fields.Html(
        string='Weekly Schedule',
        compute='_compute_schedule_only_display',
        readonly=True,
        sanitize=False,
    )

    teacher_id = fields.Many2one(
        'school.teacher', string='Subject Teacher',
        compute='_compute_teacher_id', store=True,
    )

    @api.depends('schedule_slot_id.teacher_id')
    def _compute_teacher_id(self):
        for line in self:
            teachers = line.schedule_slot_id.mapped('teacher_id')
            line.teacher_id = teachers[:1] if teachers else False

    @api.depends('schedule_slot_id.name', 'schedule_slot_id.teacher_id', 'schedule_slot_id.teacher_id.name')
    def _compute_schedule_display(self):
        for line in self:
            slots = line.schedule_slot_id.sorted(
                key=lambda slot: (slot.day_order, slot.period)
            )
            line.schedule_display = '\n'.join(
                '%s — %s' % (
                    slot.name,
                    slot.teacher_id.name if slot.teacher_id else 'Teacher not assigned',
                )
                for slot in slots
            )

    @api.depends('schedule_slot_id.name')
    def _compute_schedule_only_display(self):
        for line in self:
            slots = line.schedule_slot_id.sorted(
                key=lambda slot: (slot.day_order, slot.period)
            )
            # The Enrollment Register already identifies the shift in Class
            # Placement, so omit it here.  The transcript continues to use
            # schedule_display above, which retains the full slot name and teacher.
            badges = []
            for slot in slots:
                label = slot.name or ''
                if ' - ' in label:
                    label = label.split(' - ', 1)[1]
                badges.append(
                    '<span class=\"o_weekly_schedule_badge\">%s</span>'
                    % escape(label)
                )
            line.schedule_only_display = Markup(
                '<div class=\"o_weekly_schedule_badge_list\">%s</div>'
                % ''.join(str(badge) for badge in badges)
            )

    @api.onchange('subject_id')
    def _onchange_subject_id(self):
        for line in self:
            if line.schedule_slot_id and any(
                slot.subject_id != line.subject_id
                for slot in line.schedule_slot_id
            ):
                line.schedule_slot_id = False

    @api.constrains('subject_id', 'schedule_slot_id')
    def _check_schedule_period(self):
        for line in self:
            if not line.subject_id or not line.schedule_slot_id:
                continue

            if any(
                slot.subject_id != line.subject_id
                for slot in line.schedule_slot_id
            ):
                raise ValidationError(
                    'Every selected timetable slot must belong to the selected subject.'
                )
            for slot in line.schedule_slot_id:
                if slot.schedule_id.classroom_id != line.enrollment_id.class_id:
                    raise ValidationError(
                        'The selected timetable slot must belong to the selected class.'
                    )
                if slot.shift != line.enrollment_id.shift:
                    raise ValidationError(
                        'The selected timetable slot must match the enrollment shift.'
                    )

    @api.constrains('subject_id', 'enrollment_id')
    def _check_subject_year(self):
        for line in self:
            if not line.subject_id or not line.enrollment_id:
                continue

            if not line.enrollment_id.term_id:
                continue

            if (
                line.subject_id.year_level
                != line.enrollment_id.term_id.year_level
            ):
                raise ValidationError(
                    'This subject is not available for the selected academic year.'
                )

    _sql_constraints = [
        (
            'unique_enrollment_subject',
            'unique(enrollment_id, subject_id)',
            'A subject can only be added once to an enrollment.',
        ),
    ]