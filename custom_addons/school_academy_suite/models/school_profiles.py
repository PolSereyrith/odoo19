from odoo import api, fields, models, _, Command
from odoo.exceptions import AccessError, UserError


class SchoolStudent(models.Model):
    _inherit = 'school.student'

    partner_id = fields.Many2one(
        'res.partner', string='Contact', readonly=True, copy=False, index=True,
        ondelete='set null', help='Linked native Odoo contact used by Contacts, CRM, Sales and Invoicing.',
    )
    assignment_ids = fields.Many2many(
        'school.assignment', compute='_compute_my_learning_work', compute_sudo=True,
        string='My Assignments',
    )
    exam_ids = fields.Many2many(
        'school.exam', compute='_compute_my_learning_work', compute_sudo=True,
        string='My Exams',
    )
    exam_result_ids = fields.Many2many(
        'school.exam.result', compute='_compute_my_learning_work', compute_sudo=True,
        string='My Examination Results',
    )
    pending_assignment_count = fields.Integer(
        compute='_compute_my_learning_work', string='Pending Assignments',
    )
    upcoming_exam_count = fields.Integer(
        compute='_compute_my_learning_work', string='Upcoming Exams',
    )

    @api.depends(
        'user_id', 'class_id', 'status', 'subject_ids', 'subject_ids.enroll_subject_id',
        'subject_ids.active', 'subject_ids.class_id', 'subject_ids.shift', 'subject_ids.is_makeup',
        'subject_ids.enrollment_id.status', 'subject_ids.student_id.active',
    )
    def _compute_my_learning_work(self):
        Assignment = self.env['school.assignment'].sudo()
        Exam = self.env['school.exam'].sudo()
        today = fields.Date.context_today(self)
        for student in self:
            snapshots = student.subject_ids.filtered(
                lambda snapshot: snapshot.active
                and snapshot.enroll_subject_id
                and snapshot.enrollment_id
                and snapshot.enrollment_id.status in ('approved', 'enrolled')
                and snapshot.shift
                and snapshot.student_id.status == 'active'
            )
            eligible_pairs = set()
            for snapshot in snapshots:
                classroom = snapshot.class_id or (student.class_id if not snapshot.is_makeup else False)
                if classroom:
                    eligible_pairs.add((snapshot.enroll_subject_id.id, classroom.id, snapshot.shift))

            subject_ids = list({pair[0] for pair in eligible_pairs})
            classroom_ids = list({pair[1] for pair in eligible_pairs})
            shifts = list({pair[2] for pair in eligible_pairs})
            assignment_candidates = Assignment.search([
                ('state', 'in', ['published', 'closed']), ('subject_id', 'in', subject_ids),
                ('classroom_id', 'in', classroom_ids), ('shift', 'in', shifts),
            ]) if eligible_pairs else Assignment.browse()
            exam_candidates = Exam.search([
                ('state', 'in', ['published', 'done']), ('subject_id', 'in', subject_ids),
                ('classroom_id', 'in', classroom_ids), ('shift', 'in', shifts),
            ]) if eligible_pairs else Exam.browse()
            assignments = assignment_candidates.filtered(
                lambda item: (item.subject_id.id, item.classroom_id.id, item.shift) in eligible_pairs
            )
            exams = exam_candidates.filtered(
                lambda item: (item.subject_id.id, item.classroom_id.id, item.shift) in eligible_pairs
            )
            student.assignment_ids = assignments
            student.exam_ids = exams
            student.exam_result_ids = self.env['school.exam.result'].sudo().search([('student_id', '=', student.id)])
            student.pending_assignment_count = len(assignments.filtered(
                lambda item: item.state == 'published' and not item.submission_ids.filtered(lambda sub: sub.student_id == student and sub.state in ('submitted', 'late', 'graded'))
            ))
            student.upcoming_exam_count = len(exams.filtered(lambda item: item.state == 'published' and item.exam_date and item.exam_date >= today))

    def _sync_native_contact(self):
        Partner = self.env['res.partner'].sudo()
        for student in self.sudo():
            partner = student.partner_id
            if student.user_id and student.user_id.partner_id:
                partner = student.user_id.partner_id
            elif student.enrollment_student_id:
                applicant = self.env['enroll.student'].sudo().browse(student.enrollment_student_id).exists()
                if applicant and applicant.partner_id:
                    partner = applicant.partner_id
            values = {
                'name': student.name or _('Student'),
                'email': student.email or False,
                'phone': student.phone or False,
                'street': student.address or False,
                'company_type': 'person',
                'type': 'contact',
            }
            if partner:
                partner.write(values)
            else:
                partner = Partner.create(values)
            if student.partner_id != partner:
                super(SchoolStudent, student).write({'partner_id': partner.id})
            if student.enrollment_student_id:
                applicant = self.env['enroll.student'].sudo().browse(student.enrollment_student_id).exists()
                if applicant and applicant.partner_id != partner:
                    super(EnrollmentStudent, applicant).write({'partner_id': partner.id})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_native_contact()
        return records

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get('skip_school_contact_sync') and {
            'name', 'email', 'phone', 'address', 'user_id', 'partner_id'
        }.intersection(vals):
            self._sync_native_contact()
        return result

    def action_open_native_contact(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system'):
            if self.user_id != self.env.user:
                raise AccessError(_('You can only open your own contact.'))
        if not self.partner_id:
            self._sync_native_contact()
        return {
            'type': 'ir.actions.act_window', 'name': _('Contact'),
            'res_model': 'res.partner', 'res_id': self.partner_id.id,
            'view_mode': 'form', 'target': 'current',
        }

    def action_open_student_invoices(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system') and self.user_id != self.env.user:
            raise AccessError(_('You can only view your own invoices.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('Student Invoices'),
            'res_model': 'account.move', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.partner_id.id), ('move_type', '=', 'out_invoice')],
            'context': {'default_partner_id': self.partner_id.id, 'default_move_type': 'out_invoice'},
        }

    def action_open_student_sales(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system') and self.user_id != self.env.user:
            raise AccessError(_('You can only view your own sales orders.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('Student Sales Orders'),
            'res_model': 'sale.order', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.partner_id.id)],
            'context': {'default_partner_id': self.partner_id.id},
        }

    def action_open_student_crm(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system') and self.user_id != self.env.user:
            raise AccessError(_('You can only view CRM records linked to your own contact.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('CRM Opportunities'),
            'res_model': 'crm.lead', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.partner_id.id)],
            'context': {'default_partner_id': self.partner_id.id},
        }


class SchoolTeacher(models.Model):
    _inherit = 'school.teacher'

    partner_id = fields.Many2one(
        'res.partner', string='Contact', readonly=True, copy=False, index=True,
        ondelete='set null', help='Linked native Odoo contact.',
    )
    hr_employee_id = fields.Many2one(
        'hr.employee', string='Employee', readonly=True, copy=False, index=True,
        ondelete='set null', help='Linked employee record in the Odoo Employees app.',
    )
    profile_schedule_slot_ids = fields.Many2many(
        'enroll.schedule.slot', compute='_compute_teacher_profile_data', compute_sudo=True,
        string='My Teaching Schedule',
    )
    profile_student_ids = fields.Many2many(
        'school.student', compute='_compute_teacher_profile_data', compute_sudo=True,
        string='Assigned Students',
    )
    profile_classroom_ids = fields.Many2many(
        'school.classroom', compute='_compute_teacher_profile_data', compute_sudo=True,
        string='Assigned Classes',
    )
    profile_assigned_class_count = fields.Integer(
        compute='_compute_teacher_profile_data', string='Assigned Classes',
    )
    profile_active_subject_count = fields.Integer(
        compute='_compute_teacher_profile_data', string='Teaching Subjects',
    )
    profile_assigned_student_count = fields.Integer(
        compute='_compute_teacher_profile_data', string='Assigned Students',
    )
    profile_assignment_ids = fields.One2many(
        'school.assignment', 'teacher_id', string='Assignments', readonly=True,
    )
    profile_exam_ids = fields.One2many(
        'school.exam', 'teacher_id', string='Exams', readonly=True,
    )

    @api.depends(
        'user_id', 'specialization_subject_ids',
        'schedule_slot_ids', 'schedule_slot_ids.schedule_id.active',
        'schedule_slot_ids.schedule_id.classroom_id',
        'schedule_slot_ids.schedule_id.classroom_id.active',
        'schedule_slot_ids.subject_id',
        'student_subject_ids', 'student_subject_ids.active',
        'student_subject_ids.student_id.active', 'student_subject_ids.student_id.status',
        'student_subject_ids.enrollment_id.status',
    )
    def _compute_teacher_profile_data(self):
        Slot = self.env['enroll.schedule.slot'].sudo()
        Snapshot = self.env['school.student.subject'].sudo()
        for teacher in self:
            slots = Slot.search([
                ('teacher_id', '=', teacher.id),
                ('schedule_id.active', '=', True),
                ('schedule_id.classroom_id.active', '=', True),
            ])
            classrooms = slots.mapped('schedule_id.classroom_id').filtered('active')
            snapshots = Snapshot.search([
                ('teacher_id', '=', teacher.id),
                ('active', '=', True),
                ('student_id.active', '=', True),
                ('student_id.status', '=', 'active'),
                ('enrollment_id.status', 'in', ['approved', 'enrolled']),
            ])
            students = snapshots.mapped('student_id')
            teacher.profile_schedule_slot_ids = slots
            teacher.profile_student_ids = students
            teacher.profile_classroom_ids = classrooms
            teacher.profile_assigned_class_count = len(classrooms)
            teacher.profile_active_subject_count = len(set(slots.mapped('subject_id').ids))
            teacher.profile_assigned_student_count = len(students)

    def _sync_native_contact_and_employee(self):
        Partner = self.env['res.partner'].sudo()
        Employee = self.env['hr.employee'].sudo()
        for teacher in self.sudo():
            partner = teacher.partner_id
            if teacher.user_id and teacher.user_id.partner_id:
                partner = teacher.user_id.partner_id
            partner_values = {
                'name': teacher.name or _('Teacher'),
                'email': teacher.email or False,
                'phone': teacher.phone or False,
                'company_type': 'person',
                'type': 'contact',
            }
            if partner:
                partner.write(partner_values)
            else:
                partner = Partner.create(partner_values)
            employee = teacher.hr_employee_id
            if not employee and teacher.user_id:
                employee = Employee.search([('user_id', '=', teacher.user_id.id)], limit=1)
            employee_values = {
                'name': teacher.name or _('Teacher'),
                'work_email': teacher.email or False,
                'work_phone': teacher.phone or False,
                'user_id': teacher.user_id.id or False,
                'company_id': (teacher.user_id.company_id.id if teacher.user_id else self.env.company.id),
                'active': teacher.active,
            }
            # Reuse the same partner in Contacts and Employees where the installed
            # HR version exposes work_contact_id, avoiding duplicate people.
            if 'work_contact_id' in Employee._fields:
                employee_values['work_contact_id'] = partner.id
            if 'image_1920' in Employee._fields and teacher.image_1920:
                employee_values['image_1920'] = teacher.image_1920
            if employee:
                employee.write(employee_values)
            else:
                employee = Employee.create(employee_values)
            link_values = {'partner_id': partner.id}
            if employee:
                link_values['hr_employee_id'] = employee.id
            if teacher.partner_id != partner or (employee and teacher.hr_employee_id != employee):
                super(SchoolTeacher, teacher).write(link_values)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_native_contact_and_employee()
        return records

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get('skip_school_contact_sync') and {
            'name', 'email', 'phone', 'active', 'user_id', 'partner_id', 'hr_employee_id', 'image_1920'
        }.intersection(vals):
            self._sync_native_contact_and_employee()
        return result

    @api.model
    def action_open_my_profile(self):
        if not self.env.user.has_group('school_system.group_school_teacher'):
            raise AccessError(_('Only teacher accounts can open My Profile.'))
        teacher = self.sudo().with_context(active_test=False).search(
            [('user_id', '=', self.env.uid)], limit=2,
        )
        if not teacher:
            raise UserError(_('No teacher profile is linked to this account. Please contact the school administrator.'))
        if len(teacher) > 1:
            raise AccessError(_('More than one teacher profile is linked to this account.'))
        teacher.with_user(self.env.user).check_access_rights('read')
        teacher.with_user(self.env.user).check_access_rule('read')
        view = self.env.ref('school_academy_suite.view_school_teacher_my_profile_form')
        return {
            'type': 'ir.actions.act_window', 'name': _('My Profile'),
            'res_model': 'school.teacher', 'res_id': teacher.id,
            'view_mode': 'form', 'views': [(view.id, 'form')],
            'target': 'current',
            'context': {'form_view_initial_mode': 'readonly', 'create': False, 'edit': False, 'delete': False},
        }

    def action_open_native_contact(self):
        self.ensure_one()
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system') and self.user_id != self.env.user:
            raise AccessError(_('You can only open your own contact.'))
        return {'type': 'ir.actions.act_window', 'name': _('Contact'), 'res_model': 'res.partner', 'res_id': self.partner_id.id, 'view_mode': 'form'}

    def action_open_employee(self):
        self.ensure_one()
        if not (self.env.user.has_group('base.group_system') or self.env.user.has_group('hr.group_hr_user')):
            raise AccessError(_('Access to employee records requires the Odoo HR User permission.'))
        if not self.env.user.has_group('school_system.group_school_admin') and not self.env.user.has_group('base.group_system') and self.user_id != self.env.user:
            raise AccessError(_('You can only open your own employee profile.'))
        if not self.hr_employee_id:
            self._sync_native_contact_and_employee()
        return {'type': 'ir.actions.act_window', 'name': _('Employee'), 'res_model': 'hr.employee', 'res_id': self.hr_employee_id.id, 'view_mode': 'form'}


class SchoolClassroom(models.Model):
    _inherit = 'school.classroom'

    def action_open_teacher_class_students(self):
        """Open the signed-in teacher's assigned students for this class.

        The class must have an active timetable slot assigned to the teacher.
        Students are resolved from that teacher's active subject snapshots so a
        teacher cannot use a forged action context to inspect another class.
        """
        self.ensure_one()
        user = self.env.user
        if not user.has_group('school_system.group_school_teacher'):
            raise AccessError(_('Only teacher accounts can open their class roster.'))

        Teacher = self.env['school.teacher'].sudo()
        teachers = Teacher.search([('user_id', '=', user.id)], limit=2)
        if not teachers:
            raise AccessError(_('Your user account is not linked to a teacher profile.'))
        if len(teachers) > 1:
            raise AccessError(_('More than one teacher profile is linked to your account.'))
        teacher = teachers[0]

        assigned_slots = self.env['enroll.schedule.slot'].sudo().search([
            ('teacher_id', '=', teacher.id),
            ('schedule_id.active', '=', True),
            ('schedule_id.classroom_id', '=', self.id),
            ('schedule_id.classroom_id.active', '=', True),
        ])
        if not assigned_slots:
            raise AccessError(_('You can only view students in classes assigned to your teaching timetable.'))

        snapshots = self.env['school.student.subject'].sudo().search([
            ('teacher_id', '=', teacher.id),
            ('active', '=', True),
            ('student_id.active', '=', True),
            ('student_id.status', '=', 'active'),
            ('enrollment_id.status', 'in', ['approved', 'enrolled']),
        ])
        class_snapshots = snapshots.filtered(
            lambda snapshot: (
                snapshot.class_id == self
                or (not snapshot.is_makeup and snapshot.student_id.class_id == self)
            )
        )
        students = class_snapshots.mapped('student_id')
        students = students.filtered(lambda student: student.active and student.status == 'active')

        list_view = self.env.ref(
            'school_academy_suite.view_school_teacher_class_students_popup_list'
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Students — %s') % self.display_name,
            'res_model': 'school.student',
            'view_mode': 'list',
            'views': [(list_view.id, 'list')],
            'domain': [('id', 'in', students.ids)],
            'target': 'new',
            'context': {
                'create': False,
                'edit': False,
                'delete': False,
                'default_class_id': self.id,
            },
        }


class EnrollmentStudent(models.Model):
    _inherit = 'enroll.student'

    partner_id = fields.Many2one(
        'res.partner', string='Contact', readonly=True, copy=False, index=True,
        ondelete='set null', help='Native Odoo contact shared with the applicant and resulting student profile.',
    )
    crm_lead_ids = fields.One2many('crm.lead', 'enroll_student_id', string='CRM Opportunities', readonly=True)

    def _sync_native_partner(self):
        Partner = self.env['res.partner'].sudo()
        for applicant in self.sudo():
            partner = applicant.partner_id
            linked_school_student = self.env['school.student'].sudo().search([
                ('enrollment_student_id', '=', applicant.id),
            ], limit=1)
            if linked_school_student and linked_school_student.user_id and linked_school_student.user_id.partner_id:
                partner = linked_school_student.user_id.partner_id
            elif linked_school_student and linked_school_student.partner_id:
                partner = linked_school_student.partner_id
            values = {
                'name': applicant.name or _('Applicant'),
                'email': applicant.email or False,
                'phone': applicant.phone or False,
                'street': applicant.address or False,
                'company_type': 'person',
                'type': 'contact',
            }
            if partner:
                partner.write(values)
            else:
                partner = Partner.create(values)
            if applicant.partner_id != partner:
                super(EnrollmentStudent, applicant).write({'partner_id': partner.id})
            if linked_school_student and linked_school_student.partner_id != partner:
                super(SchoolStudent, linked_school_student).write({'partner_id': partner.id})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_native_partner()
        return records

    def write(self, vals):
        result = super().write(vals)
        if {'first_name', 'last_name', 'email', 'phone', 'address', 'partner_id', 'school_student_id'}.intersection(vals):
            self._sync_native_partner()
        return result

    def action_open_crm_opportunities(self):
        self.ensure_one()
        if not (self.env.user.has_group('school_system.group_school_admin') or self.env.user.has_group('base.group_system')):
            raise AccessError(_('Only school administrators can open applicant CRM opportunities.'))
        self._sync_native_partner()
        return {
            'type': 'ir.actions.act_window', 'name': _('Applicant CRM Opportunities'),
            'res_model': 'crm.lead', 'view_mode': 'list,form',
            'domain': [('enroll_student_id', '=', self.id)],
            'context': {'default_enroll_student_id': self.id, 'default_partner_id': self.partner_id.id},
        }


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    enroll_student_id = fields.Many2one('enroll.student', string='School Applicant', ondelete='set null', index=True)

    @api.onchange('enroll_student_id')
    def _onchange_enroll_student_id(self):
        for lead in self:
            if lead.enroll_student_id:
                applicant = lead.enroll_student_id
                lead.partner_id = applicant.partner_id
                lead.contact_name = applicant.name
                lead.email_from = applicant.email
                lead.phone = applicant.phone


class ResUsers(models.Model):
    _inherit = 'res.users'

    school_role_label = fields.Char(compute='_compute_school_role_label', string='School Role')

    @api.depends('group_ids')
    def _compute_school_role_label(self):
        for user in self:
            if user.has_group('school_system.group_school_admin') or user.has_group('base.group_system'):
                label = _('Administrator')
            elif user.has_group('school_system.group_school_teacher'):
                label = _('Teacher')
            elif user.has_group('school_system.group_school_student'):
                label = _('Student')
            else:
                label = _('Internal User')
            user.school_role_label = label
