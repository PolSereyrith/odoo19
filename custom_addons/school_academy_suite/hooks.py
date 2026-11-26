import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Idempotently connect existing school records to native Odoo records."""
    try:
        # Normalize legacy manually-entered holiday events so the attendance
        # guard and role-based calendars recognize them after the upgrade.
        legacy_holidays = env['custom.calendar.event'].sudo().with_context(active_test=False).search([
            '|', '|',
            ('is_public_holiday', '=', True),
            ('school_event_type', '=', 'holiday'),
            ('category', '=', 'holiday'),
        ])
        if legacy_holidays:
            legacy_holidays.write({
                'is_public_holiday': True,
                'school_event_type': 'holiday',
                'audience': 'all_school',
            })
        applicants = env['enroll.student'].sudo().with_context(active_test=False).search([])
        applicants._sync_native_partner()
        students = env['school.student'].sudo().with_context(active_test=False).search([])
        students._sync_native_contact()
        teachers = env['school.teacher'].sudo().with_context(active_test=False).search([])
        teachers._sync_native_contact_and_employee()
        env['school.schedule.calendar.event'].sudo()._refresh_occurrences()
        _logger.info(
            'School Academy Suite linked %s student contacts and %s teacher contacts/employees.',
            len(students), len(teachers),
        )
    except Exception:
        # Do not silently break module installation. The failure remains visible
        # in the server log so the administrator can investigate and retry.
        _logger.exception('School Academy Suite native-record synchronization failed.')
