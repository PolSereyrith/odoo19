from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Backfill complete Major/year subject snapshots for existing students."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['enroll.enrollment']._sync_active_school_subject_snapshots()
    # Create any missing attendance entries for today after all subject
    # snapshots have been reconciled. Existing marks are left untouched.
    env['school.attendance']._cron_generate_daily_attendance()
