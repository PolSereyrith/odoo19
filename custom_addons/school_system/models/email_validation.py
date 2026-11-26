"""Shared email normalization and duplicate protection for school profiles.

The Enrollment System mirrors an applicant into school.student.  The helper
therefore understands that one enroll.student + its linked school.student are
one person, while rejecting reuse across different people, teachers, contacts,
and login accounts.
"""


def normalize_school_email(value):
    return (value or '').strip().casefold()


def _matching_email(records, email):
    return records.filtered(lambda record: normalize_school_email(record.email) == email)


def ensure_unique_school_email(
    env,
    email,
    *,
    student_id=None,
    teacher_id=None,
    enrollment_student_id=None,
    user_id=None,
):
    email = normalize_school_email(email)
    if not email:
        return True

    # Serialize concurrent creates/updates using the same normalized address.
    # This closes the cross-model race that ordinary @api.constrains checks
    # alone cannot prevent. The lock is transaction-scoped.
    env.cr.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', [email])

    checks = []

    if 'school.student' in env.registry.models:
        domain = [('email', '=ilike', email)]
        if student_id:
            domain.append(('id', '!=', student_id))
        duplicates = _matching_email(
            env['school.student'].sudo().with_context(active_test=False).search(domain),
            email,
        )
        if duplicates:
            record = duplicates[:1]
            checks.append(('Student', record.display_name))

    if 'school.teacher' in env.registry.models:
        domain = [('email', '=ilike', email)]
        if teacher_id:
            domain.append(('id', '!=', teacher_id))
        duplicates = _matching_email(
            env['school.teacher'].sudo().with_context(active_test=False).search(domain),
            email,
        )
        if duplicates:
            record = duplicates[:1]
            checks.append(('Teacher', record.display_name))

    if 'enroll.student' in env.registry.models:
        domain = [('email', '=ilike', email)]
        if enrollment_student_id:
            domain.append(('id', '!=', enrollment_student_id))
        elif student_id and 'school_student_id' in env['enroll.student']._fields:
            domain.append(('school_student_id', '!=', student_id))
        duplicates = _matching_email(
            env['enroll.student'].sudo().with_context(active_test=False).search(domain),
            email,
        )
        if duplicates:
            record = duplicates[:1]
            checks.append(('Applicant', record.display_name))

    Users = env['res.users'].sudo().with_context(active_test=False)
    user_domain = ['|', ('login', '=ilike', email), ('partner_id.email', '=ilike', email)]
    if user_id:
        user_domain.append(('id', '!=', user_id))
    duplicate_users = Users.search(user_domain).filtered(
        lambda item: (
            normalize_school_email(item.login) == email
            or normalize_school_email(item.partner_id.email) == email
        )
    )
    if duplicate_users:
        checks.append(('User account', duplicate_users[:1].display_name))

    # Also catch email addresses already used by a contact without a login.
    Partners = env['res.partner'].sudo().with_context(active_test=False)
    partner_domain = [('email', '=ilike', email)]
    own_partner_id = False
    if user_id:
        own_user = Users.browse(user_id).exists()
        own_partner_id = own_user.partner_id.id if own_user else False
    if own_partner_id:
        partner_domain.append(('id', '!=', own_partner_id))
    duplicate_partners = Partners.search(partner_domain).filtered(
        lambda item: normalize_school_email(item.email) == email
    )
    if duplicate_partners:
        checks.append(('Contact', duplicate_partners[:1].display_name))

    if checks:
        kind, name = checks[0]
        from odoo.exceptions import ValidationError
        from odoo import _
        raise ValidationError(_(
            'The email address "%(email)s" is already used by %(kind)s "%(name)s". '
            'Please use a unique email address.'
        ) % {'email': email, 'kind': kind, 'name': name})
    return True
