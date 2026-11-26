from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SchoolTeacher(models.Model):
    _inherit = 'school.teacher'

    specialization_subject_ids = fields.Many2many(
        'enroll.subject',
        'school_teacher_specialization_subject_rel',
        'teacher_id', 'subject_id',
        string='Specializations',
        domain="[('active', '=', True), ('major_id.active', '=', True)]",
    )
    specialization_display = fields.Char(
        string='Specialization', compute='_compute_specialization_display',
    )
    student_subject_ids = fields.One2many(
        'school.student.subject', 'teacher_id', string='Teaching Assignments',
    )
    schedule_slot_ids = fields.One2many(
        'enroll.schedule.slot', 'teacher_id', string='Timetable Assignments',
    )
    programme_ids = fields.Many2many(
        'enroll.major',
        'school_teacher_programme_rel',
        'teacher_id', 'major_id',
        string='Programmes',
        compute='_compute_programme_ids',
        store=True,
        readonly=True,
    )

    @api.depends(
        'specialization_subject_ids.major_id',
        'student_subject_ids.active',
        'student_subject_ids.major_id',
    )
    def _compute_programme_ids(self):
        for teacher in self:
            specialized_majors = teacher.specialization_subject_ids.mapped('major_id')
            assigned_majors = teacher.student_subject_ids.filtered(
                lambda item: item.active and item.major_id
            ).mapped('major_id')
            teacher.programme_ids = specialized_majors | assigned_majors

    @api.depends(
        'student_ids',
        'student_subject_ids',
        'student_subject_ids.active',
        'student_subject_ids.student_id',
    )
    def _compute_student_count(self):
        # Count unique students taught through subject-level timetable
        # assignments as well as students linked through the legacy
        # class-coordinator teacher field.
        for teacher in self:
            assigned_students = teacher.student_ids
            subject_students = teacher.student_subject_ids.filtered(
                lambda snapshot: snapshot.active and snapshot.student_id
            ).mapped('student_id')
            teacher.student_count = len(assigned_students | subject_students)

    def write(self, vals):
        result = super().write(vals)
        if 'specialization_subject_ids' in vals and not self.env.context.get('skip_specialization_validation'):
            slots = self.env['enroll.schedule.slot'].search([
                ('teacher_id', 'in', self.ids),
                ('subject_id', '!=', False),
            ])
            incompatible = slots.filtered(
                lambda slot: (
                    not slot.teacher_id.specialization_subject_ids
                    or slot.subject_id not in slot.teacher_id.specialization_subject_ids
                )
            )
            if incompatible:
                raise ValidationError(
                    'A teacher is assigned to timetable subjects outside their specialization. '
                    'Update the timetable assignments before changing this specialization.'
                )
        return result

    @api.depends('specialization_subject_ids.name', 'specialization_subject_ids.major_id.name')
    def _compute_specialization_display(self):
        for teacher in self:
            labels = []
            seen_subject_names = set()

            # A teacher may be linked to different subject records that share
            # the same visible name (for example, one record per year level).
            # Show that subject only once on the teacher card, while leaving
            # all underlying Many2many assignments untouched.
            subjects = teacher.specialization_subject_ids.sorted(
                key=lambda subject: (
                    (subject.name or '').strip().casefold(),
                    (subject.major_id.name or '').strip().casefold(),
                    subject.id,
                )
            )
            for subject in subjects:
                subject_name = ' '.join((subject.name or '').split())
                name_key = subject_name.casefold()
                if not name_key or name_key in seen_subject_names:
                    continue
                seen_subject_names.add(name_key)

                label = subject_name
                if subject.major_id:
                    label = '%s · %s' % (subject.major_id.name, subject_name)
                labels.append(label)

            teacher.specialization_display = ', '.join(labels) or teacher.subject or ''


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    major_id = fields.Many2one(
        'enroll.major', string='Primary Major', ondelete='restrict', index=True,
        domain="[('active', '=', True)]",
    )
