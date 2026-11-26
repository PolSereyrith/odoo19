import secrets

from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .email_validation import ensure_unique_school_email, normalize_school_email

class SchoolTeacher(models.Model):
    _name = 'school.teacher'
    _inherit = ['image.mixin']
    _description = 'School Teacher'
    _rec_name = 'name'
    _order = 'id asc'

    name = fields.Char(
        string='Teacher Name',
        required=True,
    )

    employee_id = fields.Char(
        string='Employee ID',
        required=True,
        copy=False,
        readonly=True,
        default='New',
    )

    phone = fields.Char(
        string='Phone',
    )

    email = fields.Char(
        string='Email',
    )

    user_id = fields.Many2one(
        'res.users', string='User Account', readonly=True, copy=False,
        ondelete='set null', index=True,
    )

    subject = fields.Char(
        string='Specialization',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    notes = fields.Text(
        string='Notes',
    )

    student_ids = fields.One2many(
        'school.student',
        'teacher_id',
        string='Students',
    )

    student_count = fields.Integer(
        string='Assigned Students',
        compute='_compute_student_count',
    )

    _user_account_unique = models.Constraint(
        'UNIQUE(user_id)',
        'A teacher profile can only be linked to one user account.',
    )

    @api.constrains('email')
    def _check_unique_school_email(self):
        for teacher in self:
            if teacher.email:
                ensure_unique_school_email(
                    self.env, teacher.email, teacher_id=teacher.id,
                    user_id=teacher.user_id.id,
                )

    def action_create_user(self):
        """Create an internal teacher login, linked to this teacher profile."""
        self.ensure_one()
        if not (self.env.user.has_group('base.group_system') or self.env.user.has_group('school_system.group_school_admin')):
            raise AccessError(_('Only an administrator can create teacher accounts.'))
        if self.user_id:
            raise UserError(_('This teacher already has a user account.'))

        email = normalize_school_email(self.email)
        if not email or '@' not in email or any(character.isspace() for character in email):
            raise UserError(_('Enter a valid teacher email address before creating an account.'))
        ensure_unique_school_email(self.env, email, teacher_id=self.id)

        role = self.env.ref('school_system.group_school_teacher')
        temporary_password = secrets.token_urlsafe(24)
        user = self.env['res.users'].sudo().with_context(no_reset_password=True).create({
            'name': self.name,
            'login': email,
            'email': email,
            'password': temporary_password,
            'company_id': self.env.company.id,
            'company_ids': [Command.set([self.env.company.id])],
            'tz': self.env.user.tz or 'Asia/Phnom_Penh',
        })
        # Odoo 19 manages membership from res.groups.user_ids.
        role.sudo().write({'user_ids': [Command.link(user.id)]})
        self.sudo().write({'user_id': user.id})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Teacher account created'),
                'message': _('Login: %(login)s | Temporary password: %(password)s. Share it securely and ask the user to change it after their first sign-in.', login=email, password=temporary_password),
                'type': 'success',
                'sticky': True,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    @api.depends('student_ids')
    def _compute_student_count(self):
        for teacher in self:
            teacher.student_count = len(teacher.student_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'email' in vals:
                vals['email'] = normalize_school_email(vals.get('email')) or False
            if vals.get('employee_id', 'New') == 'New':
                vals['employee_id'] = self.env['ir.sequence'].next_by_code(
                    'school.teacher'
                ) or 'New'

        return super().create(vals_list)

    def write(self, vals):
        vals = dict(vals)
        if 'email' in vals:
            vals['email'] = normalize_school_email(vals.get('email')) or False
            if not vals['email'] and any(teacher.user_id for teacher in self):
                raise ValidationError(_('A teacher with a user account must keep a login email.'))
        result = super().write(vals)
        if {'email', 'name'}.intersection(vals):
            for teacher in self.filtered('user_id'):
                user_values = {'name': teacher.name}
                if 'email' in vals:
                    user_values.update({
                        'login': teacher.email,
                        'email': teacher.email,
                    })
                teacher.user_id.sudo().write(user_values)
        return result

    @api.model
    def action_generate_demo_teachers(self, *args, **kwargs):
        """Create 30 uniquely identified demo teachers for testing."""
        Teacher = self.env['school.teacher']
        existing_rows = Teacher.with_context(active_test=False).search([]).read(['name', 'email', 'phone'])

        def normalize_text(value):
            return ' '.join((value or '').split()).casefold()

        def normalize_phone(value):
            return ''.join(character for character in (value or '') if character.isdigit())

        used_names = {normalize_text(row.get('name')) for row in existing_rows}
        used_emails = {normalize_text(row.get('email')) for row in existing_rows}
        used_phones = {normalize_phone(row.get('phone')) for row in existing_rows}

        vals_list = []
        index = 1
        while len(vals_list) < 30 and index <= 99999:
            suffix = f'{index:03d}'
            name = f'Demo Teacher {suffix}'
            email = f'demo.teacher{suffix}@example.com'
            phone = f'+855 10 900 {suffix}'

            normalized_name = normalize_text(name)
            normalized_email = normalize_text(email)
            normalized_phone_value = normalize_phone(phone)

            # Avoid collisions with existing teachers, including manually
            # created records and records generated by an earlier click.
            if (
                normalized_name not in used_names
                and normalized_email not in used_emails
                and normalized_phone_value not in used_phones
            ):
                vals_list.append({
                    'name': name,
                    'email': email,
                    'phone': phone,
                    # Specialization is deliberately left empty for manual setup.
                })
                used_names.add(normalized_name)
                used_emails.add(normalized_email)
                used_phones.add(normalized_phone_value)

            index += 1

        if len(vals_list) != 30:
            raise UserError(_(
                'Could not find 30 unused demo teacher names, email addresses, '
                'and phone numbers. Please review existing teacher records.'
            ))

        Teacher.create(vals_list)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo teachers generated'),
                'message': _('30 teachers were created. Specializations were left empty.'),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }
