from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Rebuild complete subject, score, and today's attendance snapshots.

    Existing scores, grades, attendance statuses, and staff notes are preserved.
    The attendance generator invokes the full curriculum sync first, then adds
    missing subject/day rows and corrects stale class/shift references.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})

    env['school.attendance'].sudo()._cron_generate_daily_attendance()
    env['school.student'].sudo().with_context(active_test=False).search([])._ensure_score_lines_for_subjects()
