from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Create a standard Odoo product for every existing Supplies book.

    The sync is idempotent: books that already have a linked product are
    updated rather than duplicated.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    books = env['enroll.major.book'].with_context(active_test=False).search([])
    books._sync_odoo_products()
