from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

class SchoolClassroom(models.Model):
    _name = 'school.classroom'
    _description = 'School Classroom'
    _rec_name = 'name'
    _order = 'name'

    name = fields.Char(
        string='Class Name',
        required=True,
    )

    code = fields.Char(
        string='Class Code',
        required=True,
        copy=False,
    )

    teacher_id = fields.Many2one(
        'school.teacher',
        string='Teacher',
        ondelete='set null',
    )

    student_ids = fields.One2many(
        'school.student',
        'class_id',
        string='Students',
    )

    student_count = fields.Integer(
        string='Students',
        compute='_compute_student_count',
    )

    # Student-facing card metrics are evaluated for the logged-in student.
    # A student may see a regular class and additional make-up classes.
    student_card_is_student = fields.Boolean(
        string='Student Card',
        compute='_compute_student_card_shift_summary',
    )
    student_card_shift_display = fields.Char(
        string='My Shift',
        compute='_compute_student_card_shift_summary',
    )
    student_card_shift_count_display = fields.Char(
        string='Students in My Shift',
        compute='_compute_student_card_shift_summary',
    )
    student_card_count_value = fields.Integer(
        string='Students in Selected Shift',
        compute='_compute_student_card_shift_summary',
    )
    student_card_has_single_shift = fields.Boolean(
        string='Has One Student Shift',
        compute='_compute_student_card_shift_summary',
    )

    @api.depends_context('uid')
    def _compute_student_card_shift_summary(self):
        """Resolve the signed-in student's shift for each visible classroom.

        Enrollment bridges in older databases are not always populated
        consistently.  The make-up classroom visibility rule resolves records
        through ``enroll.student.school_student_id``; use that same source as
        the primary lookup, then fall back to the other supported links and to
        the student's stored subject snapshots (which carry class + shift).
        """
        is_student_user = self.env.user.has_group('school_system.group_school_student')
        Student = self.env['school.student'].sudo()
        student = Student.search([('user_id', '=', self.env.uid)], limit=1) if is_student_user else Student.browse()
        has_enrollment_model = 'enroll.enrollment' in self.env.registry.models
        Enrollment = self.env['enroll.enrollment'].sudo() if has_enrollment_model else False
        EnrollmentStudent = (
            self.env['enroll.student'].sudo()
            if 'enroll.student' in self.env.registry.models else False
        )
        shift_labels = {
            'morning': 'Morning',
            'afternoon': 'Afternoon',
            'night': 'Night',
        }
        shift_order = {'morning': 1, 'afternoon': 2, 'night': 3}
        visible_enrollment_statuses = ['approved', 'enrolled', 'completed']
        active_enrollment_statuses = ['approved', 'enrolled']

        # Resolve every known enroll.student bridge for this School Student.
        # The integer bridge fields are intentionally retained for compatibility
        # with existing databases and migrated records.
        enrollment_student_ids = set()
        if student:
            if student.enrollment_student_id:
                enrollment_student_ids.add(student.enrollment_student_id)
            if EnrollmentStudent:
                linked_students = EnrollmentStudent.search([
                    ('school_student_id', '=', student.id),
                ])
                enrollment_student_ids.update(linked_students.ids)

        # Snapshots are a second source of truth: each snapshot stores the exact
        # classroom and shift used when that regular or make-up subject was
        # synchronized. Include archived snapshots so completed make-up history
        # can still identify the shift for a classroom already visible to them.
        subject_snapshots = (
            student.with_context(active_test=False).subject_ids
            if student and 'subject_ids' in Student._fields
            else self.env['school.student.subject'].sudo().browse()
            if 'school.student.subject' in self.env.registry.models
            else False
        )

        for classroom in self:
            classroom.student_card_is_student = bool(is_student_user)
            classroom.student_card_shift_display = False
            classroom.student_card_shift_count_display = False
            classroom.student_card_count_value = 0
            classroom.student_card_has_single_shift = False

            if not is_student_user or not student:
                continue

            my_enrollments = Enrollment.browse() if Enrollment else False
            if Enrollment:
                common_domain = [
                    ('class_id', '=', classroom.id),
                    ('status', 'in', visible_enrollment_statuses),
                    ('shift', '!=', False),
                ]
                # Match the exact bridge used by res.users.school_makeup_class_ids
                # first. Separate searches avoid a fragile multi-OR prefix domain.
                bridge_domains = [[('student_id.school_student_id', '=', student.id)]]
                bridge_domains.append([('school_student_id', '=', student.id)])
                if enrollment_student_ids:
                    bridge_domains.append([('student_id', 'in', sorted(enrollment_student_ids))])
                if student.email:
                    # Email is globally unique across applicant/student/teacher
                    # records and Odoo logins; this repairs legacy records whose
                    # integer bridge was never backfilled.
                    bridge_domains.append([('student_id.email', '=', student.email)])
                for bridge_domain in bridge_domains:
                    my_enrollments |= Enrollment.search(
                        bridge_domain + common_domain,
                        order='enrollment_date desc, id desc',
                    )

            my_shifts = set(my_enrollments.mapped('shift')) if my_enrollments else set()

            # Subject snapshots make the lookup resilient when the enrollment's
            # stored/computed profile bridge is stale. They are especially
            # important for historical make-up attempts whose enrollment link
            # predates the current student-profile relation.
            if subject_snapshots:
                snapshot_shifts = subject_snapshots.filtered(
                    lambda snapshot: (
                        snapshot.class_id == classroom
                        and snapshot.shift
                    )
                ).mapped('shift')
                my_shifts.update(snapshot_shifts)

            # Backward-compatible fallback for a manually assigned primary class
            # whose legacy enrollment/snapshot data has not been backfilled.
            if (
                'shift' in Student._fields
                and student.class_id == classroom
                and student.shift
            ):
                my_shifts.add(student.shift)

            ordered_shifts = sorted(
                (shift for shift in my_shifts if shift in shift_labels),
                key=lambda shift: shift_order[shift],
            )
            if not ordered_shifts:
                classroom.student_card_shift_display = 'Not assigned'
                classroom.student_card_shift_count_display = 'No active shift enrollment'
                continue

            classroom.student_card_shift_display = ', '.join(
                shift_labels[shift] for shift in ordered_shifts
            )
            per_shift_lines = []
            per_shift_counts = []
            for shift in ordered_shifts:
                distinct_student_ids = set()

                # Legacy/profile fallback for regular students with a stored shift.
                if 'shift' in Student._fields:
                    regular_students = Student.search([
                        ('class_id', '=', classroom.id),
                        ('shift', '=', shift),
                        ('active', '=', True),
                        ('status', '=', 'active'),
                    ])
                    distinct_student_ids.update(regular_students.ids)

                # Count distinct active student profiles across regular and
                # make-up enrollments assigned to this exact class + shift.
                if Enrollment:
                    class_shift_enrollments = Enrollment.search([
                        ('class_id', '=', classroom.id),
                        ('shift', '=', shift),
                        ('status', 'in', active_enrollment_statuses),
                    ])
                    for enrollment in class_shift_enrollments:
                        linked_profile = enrollment.school_student_id
                        linked_id = linked_profile.id if linked_profile else enrollment.student_id.school_student_id
                        if not linked_id:
                            continue
                        profile = Student.browse(linked_id).exists()
                        if profile and profile.active and profile.status == 'active':
                            distinct_student_ids.add(profile.id)

                # Count from subject snapshots as a final bridge-independent
                # fallback. Each snapshot stores the exact class and shift, and
                # mapped('student_id') deduplicates students with several
                # subjects or multiple makeup subjects in the same shift.
                if 'school.student.subject' in self.env.registry.models:
                    snapshot_profiles = self.env['school.student.subject'].sudo().search([
                        ('class_id', '=', classroom.id),
                        ('shift', '=', shift),
                        ('active', '=', True),
                        ('student_id.active', '=', True),
                        ('student_id.status', '=', 'active'),
                    ]).mapped('student_id')
                    distinct_student_ids.update(snapshot_profiles.ids)

                count = len(distinct_student_ids)
                per_shift_counts.append(count)
                label = shift_labels[shift]
                if len(ordered_shifts) == 1:
                    per_shift_lines.append(
                        f'{count} students / {classroom.capacity or 0} capacity'
                    )
                else:
                    per_shift_lines.append(
                        f'{label}: {count} / {classroom.capacity or 0}'
                    )

            classroom.student_card_shift_count_display = ' · '.join(per_shift_lines)
            if len(ordered_shifts) == 1:
                classroom.student_card_has_single_shift = True
                classroom.student_card_count_value = per_shift_counts[0]

    @api.depends('student_ids')
    def _compute_student_count(self):
        for classroom in self:
            classroom.student_count = len(classroom.student_ids)

    attendance_ids = fields.One2many(
        'school.attendance',
        'class_id',
        string='Attendance Records',
    )

    my_attendance_ids = fields.Many2many(
        'school.attendance',
        compute='_compute_my_attendance_ids',
        string='My Attendance',
    )

    @api.depends('attendance_ids.date', 'attendance_ids.status', 'attendance_ids.notes')
    @api.depends_context('uid')
    def _compute_my_attendance_ids(self):
        # The computed value is user-dependent and intentionally non-stored.
        student = self.env['school.student'].search(
            [('user_id', '=', self.env.uid)], limit=1,
        )
        Attendance = self.env['school.attendance']
        for classroom in self:
            if not student:
                classroom.my_attendance_ids = Attendance.browse()
                continue
            classroom.my_attendance_ids = Attendance.search(
                [('class_id', '=', classroom.id), ('student_id', '=', student.id)],
                order='date desc, id desc',
            )

    # Separate computed One2many lists keep each shift isolated while their
    # inverse methods preserve editability of inline attendance records.
    attendance_morning_ids = fields.One2many(
        'school.attendance', 'class_id', string='Morning Attendance',
        compute='_compute_today_attendance', inverse='_inverse_morning_attendance',
    )
    attendance_afternoon_ids = fields.One2many(
        'school.attendance', 'class_id', string='Afternoon Attendance',
        compute='_compute_today_attendance', inverse='_inverse_afternoon_attendance',
    )
    attendance_night_ids = fields.One2many(
        'school.attendance', 'class_id', string='Night Attendance',
        compute='_compute_today_attendance', inverse='_inverse_night_attendance',
    )

    @api.depends('attendance_ids.class_id', 'attendance_ids.date', 'attendance_ids.shift', 'attendance_ids.student_id')
    def _compute_today_attendance(self):
        Attendance = self.env['school.attendance']
        today = fields.Date.context_today(self)
        for classroom in self:
            base = [('class_id', '=', classroom.id), ('date', '=', today)]
            classroom.attendance_morning_ids = Attendance.search(
                base + [('shift', '=', 'morning')], order='student_id'
            )
            classroom.attendance_afternoon_ids = Attendance.search(
                base + [('shift', '=', 'afternoon')], order='student_id'
            )
            classroom.attendance_night_ids = Attendance.search(
                base + [('shift', '=', 'night')], order='student_id'
            )

    def _inverse_morning_attendance(self):
        self._inverse_shift_attendance('morning')

    def _inverse_afternoon_attendance(self):
        self._inverse_shift_attendance('afternoon')

    def _inverse_night_attendance(self):
        self._inverse_shift_attendance('night')

    def _inverse_shift_attendance(self, shift):
        today = fields.Date.context_today(self)
        field_name = {
            'morning': 'attendance_morning_ids',
            'afternoon': 'attendance_afternoon_ids',
            'night': 'attendance_night_ids',
        }[shift]
        for classroom in self:
            for attendance in classroom[field_name]:
                values = {}
                if attendance.class_id != classroom:
                    values['class_id'] = classroom.id
                if attendance.shift != shift:
                    values['shift'] = shift
                if not attendance.date:
                    values['date'] = today
                if values:
                    attendance.write(values)

    capacity = fields.Integer(
        string='Capacity',
        default=30,
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    description = fields.Text(
        string='Description',
    )

    notes = fields.Text(
        string='Notes',
        help='Classroom-specific reminders and internal notes.',
    )
    def action_prepare_shift_attendance(self):
        """Create today's attendance rows for students assigned to the selected shift."""
        self.ensure_one()
        if self.env.user.has_group('school_system.group_school_student'):
            raise AccessError(_('Student accounts cannot generate attendance records.'))
        shift = self.env.context.get('attendance_shift')
        if shift not in ('morning', 'afternoon', 'night'):
            return False

        today = fields.Date.context_today(self)
        Subject = self.env['school.student.subject']

        # Regular subjects follow the student's current classroom in School
        # System; their enrollment snapshot may still contain the original class.
        regular_subjects = Subject.search([
            ('active', '=', True),
            ('is_makeup', '=', False),
            ('shift', '=', shift),
            ('student_id.class_id', '=', self.id),
        ])

        # Makeup subjects remain attached to the class selected for that makeup.
        makeup_subjects = Subject.search([
            ('active', '=', True),
            ('is_makeup', '=', True),
            ('shift', '=', shift),
            ('class_id', '=', self.id),
        ])

        students = (regular_subjects | makeup_subjects).mapped(
            'student_id'
        ).filtered(
            lambda student: student.active and student.status == 'active'
        )
        # Teachers may open attendance for subjects assigned to them, but their
        # ACL remains read-only; the controlled generation step is performed
        # with sudo and the subsequent list is filtered by record rules.
        Attendance = self.env['school.attendance'].sudo()
        for student in students:
            existing = Attendance.search([
                ('class_id', '=', self.id),
                ('student_id', '=', student.id),
                ('date', '=', today),
                ('shift', '=', shift),
            ], limit=1)
            if not existing:
                Attendance.create({
                    'class_id': self.id,
                    'shift': shift,
                    'student_id': student.id,
                    'date': today,
                    'status': 'present',
                })
            elif existing.class_id == self and existing.shift == shift:
                continue
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_open_shift_attendance(self):
        """Open today's attendance register for one classroom shift in a modal."""
        self.ensure_one()
        shift = self.env.context.get('attendance_shift')
        shift_labels = {
            'morning': 'Morning Shift',
            'afternoon': 'Afternoon Shift',
            'night': 'Night Shift',
        }
        if shift not in shift_labels:
            raise UserError('Please choose a valid classroom shift.')

        today = fields.Date.context_today(self)
        # The Enrollment System extension prepares one row per active enrolled
        # subject. Keep the call here so the classroom card opens a populated list.
        self.with_context(attendance_shift=shift).action_prepare_shift_attendance()

        list_view = self.env.ref(
            'school_system.view_school_attendance_shift_popup_list',
            raise_if_not_found=False,
        )
        form_view = self.env.ref(
            'school_system.view_school_attendance_form',
            raise_if_not_found=False,
        )
        views = []
        if list_view:
            views.append((list_view.id, 'list'))
        if form_view:
            views.append((form_view.id, 'form'))

        action_context = dict(self.env.context)
        action_context.update({
            'default_class_id': self.id,
            'default_shift': shift,
            'default_date': today,
        })

        domain = [
            ('class_id', '=', self.id),
            ('shift', '=', shift),
            ('date', '=', today),
        ]
        Attendance = self.env['school.attendance']
        if 'student_subject_id' in Attendance._fields:
            # The integrated system stores one attendance row per enrolled subject.
            # Hide legacy student/shift-only rows so a student is listed once per
            # actual subject registration rather than alongside obsolete duplicates.
            domain.append(('student_subject_id', '!=', False))

        action = {
            'type': 'ir.actions.act_window',
            'name': f'{shift_labels[shift]} Attendance — {self.display_name}',
            'res_model': 'school.attendance',
            'view_mode': 'list,form',
            'views': views or [(False, 'list'), (False, 'form')],
            'domain': domain,
            'context': action_context,
            'target': 'new',
        }
        search_view = self.env.ref(
            'enroll_system.view_school_attendance_search_academic',
            raise_if_not_found=False,
        )
        if search_view:
            action['search_view_id'] = search_view.id
        return action



    @api.model
    def action_generate_demo_classrooms(self, *args, **kwargs):
        """Create the standard nine A/B/C demo classrooms without duplicates."""
        Classroom = self.env['school.classroom']
        target_classes = [
            ('A1', '101'), ('A2', '102'), ('A3', '103'),
            ('B1', '201'), ('B2', '202'), ('B3', '203'),
            ('C1', '301'), ('C2', '302'), ('C3', '303'),
        ]

        existing_rows = Classroom.with_context(active_test=False).search([]).read(['name', 'code'])
        by_name = {}
        by_code = {}
        for row in existing_rows:
            name_key = (row.get('name') or '').strip().casefold()
            code_key = (row.get('code') or '').strip().casefold()
            if name_key:
                by_name.setdefault(name_key, []).append(row)
            if code_key:
                by_code.setdefault(code_key, []).append(row)

        vals_list = []
        conflicts = []
        for name, code in target_classes:
            name_matches = by_name.get(name.casefold(), [])
            code_matches = by_code.get(code.casefold(), [])

            if name_matches or code_matches:
                same_record = (
                    len(name_matches) == 1
                    and len(code_matches) == 1
                    and name_matches[0]['id'] == code_matches[0]['id']
                )
                if same_record:
                    # This exact demo classroom already exists; keep it intact.
                    continue

                conflict_details = []
                if name_matches:
                    conflict_details.append(
                        _('class name %(name)s is already used with code(s) %(codes)s',
                          name=name,
                          codes=', '.join(str(row.get('code') or '-') for row in name_matches))
                    )
                if code_matches:
                    conflict_details.append(
                        _('class code %(code)s is already used by %(names)s',
                          code=code,
                          names=', '.join(str(row.get('name') or '-') for row in code_matches))
                    )
                conflicts.append('; '.join(conflict_details))
                continue

            vals_list.append({'name': name, 'code': code})

        if conflicts:
            raise UserError(_(
                'Some demo classroom names or codes are already assigned to '
                'different classrooms. No classrooms were created. Please resolve:\n- %(details)s',
                details='\n- '.join(conflicts),
            ))

        if vals_list:
            Classroom.create(vals_list)

        created_count = len(vals_list)
        message = (
            _('%(count)s classroom(s) created. Existing classrooms were kept unchanged.',
              count=created_count)
            if created_count else
            _('All nine demo classrooms already exist; nothing was duplicated.')
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Classroom generation completed'),
                'message': message,
                'type': 'success' if created_count else 'info',
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }
