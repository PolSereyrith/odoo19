"""Post-install initialization for the native business dashboard."""


def post_init_hook(env):
    """Populate the native Spreadsheet Dashboard immediately after install."""
    env["spreadsheet.dashboard"].sudo()._cron_refresh_product_business_overview()
