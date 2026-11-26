from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.school_system.models.email_validation import (
    ensure_unique_school_email, normalize_school_email,
)

class EnrollmentStudent(models.Model):
    _name = 'enroll.student'
    _inherit = ['image.mixin']
    _description = 'Registered Student'
    _rec_name = 'name'
    _order = 'student_id'

    enrollment_ids = fields.One2many(
        'enroll.enrollment',
        'student_id',
        string='Enrollments',
    )

    study_hold_ids = fields.One2many(
        'enroll.study.hold',
        'student_id',
        string='Study Holds',
    )

    student_id = fields.Char(
        string='Student ID',
        required=True,
        copy=False,
        readonly=True,
        default='New',
    )

    school_student_id = fields.Integer(
        string='School Student Record ID',
        readonly=True,
        copy=False,
    )

    current_class_id = fields.Many2one(
        'school.classroom',
        string='Current Class',
        readonly=True,
        ondelete='set null',
        index=True,
    )

    original_class_id = fields.Many2one(
        'school.classroom',
        string='Original Class',
        readonly=True,
        copy=False,
        ondelete='restrict',
        index=True,
    )

    first_name = fields.Char(
        string='First Name',
        required=True,
    )

    last_name = fields.Char(
        string='Last Name',
        required=True,
    )

    name = fields.Char(
        string='Full Name',
        compute='_compute_name',
        store=True,
    )

    date_of_birth = fields.Date(
        string='Date of Birth',
    )

    gender = fields.Selection(
        [
            ('male', 'Male'),
            ('female', 'Female'),
            ('other', 'Other'),
        ],
        string='Gender',
    )

    phone = fields.Char(
        string='Phone',
    )

    email = fields.Char(
        string='Email',
    )

    address = fields.Text(
        string='Address',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    year_level = fields.Selection(
        [
            ('1', 'Year 1'),
            ('2', 'Year 2'),
            ('3', 'Year 3'),
            ('4', 'Year 4'),
        ],
        string='Current Year',
        default='1',
        required=True,
        readonly=True,
    )

    status = fields.Selection(
        [
            ('applicant', 'Applicant'),
            ('approved', 'Approved'),
            ('enrolled', 'Enrolled'),
            ('on_hold', 'On Hold'),
            ('graduated', 'Graduated'),
            ('withdrawn', 'Withdrawn'),
        ],
        string='Status',
        default='applicant',
        required=True,
        readonly=True,
    )

    notes = fields.Text(
        string='Notes',
    )

    @api.constrains('email')
    def _check_unique_school_email(self):
        for student in self:
            if student.email:
                school_profile = self.env['school.student'].sudo().browse(
                    student.school_student_id
                ).exists()
                ensure_unique_school_email(
                    self.env,
                    student.email,
                    student_id=school_profile.id if school_profile else None,
                    enrollment_student_id=student.id,
                    user_id=school_profile.user_id.id if school_profile and school_profile.user_id else None,
                )


    def _sync_status_from_enrollments(self):
        """Derive the applicant lifecycle from regular enrollment decisions.

        Special administrative states (on hold, withdrawn, graduated) are
        preserved. Make-up enrollments do not change the applicant lifecycle.
        """
        for student in self:
            if student.status in ('on_hold', 'withdrawn', 'graduated'):
                continue
            regular = self.env['enroll.enrollment'].sudo().search([
                ('student_id', '=', student.id),
                ('is_makeup', '=', False),
            ])
            if regular.filtered(lambda item: item.status in ('enrolled', 'completed')):
                target_status = 'enrolled'
            elif regular.filtered(lambda item: item.status == 'approved'):
                target_status = 'approved'
            else:
                target_status = 'applicant'
            if student.status != target_status:
                student.status = target_status

    def action_add_major_enrollment(self):
        self.ensure_one()
        active_enrollments = self.enrollment_ids.filtered(
            lambda item: not item.is_makeup and item.status in ('submitted', 'approved', 'enrolled')
        )
        if len(set(active_enrollments.mapped('major_id').ids)) >= 2:
            raise UserError('This student already has two active majors.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'New Major Enrollment',
            'res_model': 'enroll.enrollment',
            'view_mode': 'form',
            'target': 'current',
            'context': {'default_student_id': self.id, 'default_is_makeup': False},
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'email' in vals:
                vals['email'] = normalize_school_email(vals.get('email')) or False
            if vals.get('student_id', 'New') == 'New':
                vals['student_id'] = self.env['ir.sequence'].next_by_code(
                    'enroll.student'
                ) or 'New'

        return super().create(vals_list)

    @api.depends('first_name', 'last_name')
    def _compute_name(self):
        for student in self:
            student.name = f'{student.first_name} {student.last_name}'.strip()

    def _create_school_student(self, enrollment=None):
        SchoolStudent = self.env['school.student']

        for student in self:
            values = {
                'student_id': student.student_id,
                'name': student.name,
                'first_name': student.first_name,
                'last_name': student.last_name,
                'date_of_birth': student.date_of_birth,
                'gender': student.gender,
                'phone': student.phone,
                'email': student.email,
                'address': student.address,
                'image_1920': student.with_context(bin_size=False).image_1920 or False,
                'enrollment_student_id': student.id,
            }

            # Get class and teacher from the enrollment
            if enrollment:
                values.update({
                    'class_id': (
                        enrollment.class_id.id
                        if enrollment.class_id
                        else False
                    ),
                    'teacher_id': (
                        enrollment.teacher_id.id
                        if enrollment.teacher_id
                        else False
                    ),
                })

            school_student = False

            if student.school_student_id:
                school_student = SchoolStudent.browse(
                    student.school_student_id
                )

                if not school_student.exists():
                    student.school_student_id = False
                    school_student = False

            # Create
            if not school_student:
                school_student = SchoolStudent.with_context(
                    from_enrollment_system=True
                ).create(values)

                student.school_student_id = school_student.id

            # Update
            else:
                update_values = dict(values)
                # A student may have two Majors with separate class/shift
                # schedules. Keep the School System's primary/current class
                # stable when a second Major is enrolled; each subject snapshot
                # below still receives that enrollment's own class.
                if enrollment and not enrollment.is_makeup and school_student.class_id:
                    update_values.pop('class_id', None)
                    update_values.pop('teacher_id', None)
                school_student.with_context(
                    from_enrollment_system=True
                ).write(update_values)

            # Keep the Enrollment System student profile aligned with the
            # authoritative School System record. Record the first regular
            # enrollment class once, and never replace that historical value.
            student_values = {
                'current_class_id': school_student.class_id.id or False,
            }
            if (
                enrollment
                and not enrollment.is_makeup
                and enrollment.class_id
                and not student.original_class_id
            ):
                student_values['original_class_id'] = enrollment.class_id.id
            student.write(student_values)

            return school_student

    def _sync_school_student_image(self):
        """Make the Applicant photo the source of truth for School System."""
        SchoolStudent = self.env['school.student'].sudo().with_context(active_test=False)
        for student in self.sudo().with_context(active_test=False):
            school_student = SchoolStudent.search(
                [('enrollment_student_id', '=', student.id)], limit=1
            )
            if not school_student and student.school_student_id:
                school_student = SchoolStudent.browse(
                    student.school_student_id
                ).exists()

            if not school_student:
                continue

            image = student.with_context(bin_size=False).image_1920 or False
            if school_student.with_context(bin_size=False).image_1920 != image:
                school_student.with_context(
                    from_enrollment_system=True,
                    bin_size=False,
                ).write({'image_1920': image})

            if student.school_student_id != school_student.id:
                student.write({'school_student_id': school_student.id})

    def _sync_school_student_status(self):
        SchoolStudent = self.env['school.student']

        for student in self:
            if not student.school_student_id:
                continue

            school_student = SchoolStudent.browse(
                student.school_student_id
            )

            if not school_student.exists():
                student.school_student_id = False
                continue

            status_map = {
                'enrolled': 'active',
                'on_hold': 'on_hold',
                'graduated': 'graduated',
                'withdrawn': 'withdrawn',
            }

            school_status = status_map.get(student.status)

            if school_status:
                school_student.with_context(
                    from_enrollment_system=True
                ).write({
                    'status': school_status,
                    'active': school_status != 'withdrawn',
                })

    def write(self, vals):
        vals = dict(vals)
        if 'email' in vals:
            vals['email'] = normalize_school_email(vals.get('email')) or False
        result = super().write(vals)

        if 'email' in vals and not self.env.context.get('from_school_student'):
            for student in self.filtered('school_student_id'):
                school_profile = self.env['school.student'].sudo().browse(
                    student.school_student_id
                ).exists()
                if school_profile:
                    school_profile.with_context(from_enrollment_system=True).write({
                        'email': student.email,
                    })

        if 'status' in vals:
            self._sync_school_student_status()

        # The Applicants menu is the single source of truth for student photos.
        if 'image_1920' in vals:
            self._sync_school_student_image()

        return result