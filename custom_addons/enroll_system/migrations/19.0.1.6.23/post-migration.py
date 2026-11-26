from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Backfill School System student photos from the Applicants records."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    students = env['enroll.student'].with_context(active_test=False).search([])
    students._sync_school_student_image()
