from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Backfill all Major subjects, score lines, and subject attendance."""
    env = api.Environment(cr, SUPERUSER_ID, {})

    # The attendance generator first reconciles each approved/enrolled or
    # completed enrollment with its Major/year curriculum and class timetable.
    # It then creates one attendance row per active student-subject snapshot.
    env['school.attendance'].sudo()._cron_generate_daily_attendance()

    # Also repair snapshots that predate the current Enrollment System link,
    # ensuring every active subject has a matching score line. Existing grades
    # and marks are not changed.
    env['school.student'].sudo().search([])._ensure_score_lines_for_subjects()
