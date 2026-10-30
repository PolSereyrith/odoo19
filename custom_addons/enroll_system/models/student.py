from odoo import api, fields, models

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
    )

    notes = fields.Text(
        string='Notes',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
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
                'image_1920': student.with_context(bin_size=False).image_1920,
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
                school_student.with_context(
                    from_enrollment_system=True
                ).write(values)

            return school_student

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
        result = super().write(vals)

        if 'status' in vals:
            self._sync_school_student_status()

        # Keep the School System copy synchronized when the enrollment
        # student's photo is changed after the school record was created.
        if 'image_1920' in vals:
            for student in self:
                if not student.school_student_id:
                    continue

                school_student = self.env['school.student'].browse(
                    student.school_student_id
                ).exists()

                if school_student:
                    school_student.with_context(
                        from_enrollment_system=True,
                        bin_size=False,
                    ).write({
                        'image_1920': student.with_context(
                            bin_size=False
                        ).image_1920 or False,
                    })

        return result