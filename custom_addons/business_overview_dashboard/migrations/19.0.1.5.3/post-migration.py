import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Restore native Odoo Dashboard navigation after removing the old OWL menu override."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    Menu = env["ir.ui.menu"].sudo()
    Action = env["ir.actions.client"].sudo()
    ModelData = env["ir.model.data"].sudo()

    root_menu = env.ref("spreadsheet_dashboard.spreadsheet_dashboard_menu_root", raise_if_not_found=False)
    dashboard_menu = env.ref("spreadsheet_dashboard.spreadsheet_dashboard_menu_dashboard", raise_if_not_found=False)
    custom_action = env.ref(
        "business_overview_dashboard.action_business_overview_owl",
        raise_if_not_found=False,
    )

    # Prefer the exact native client action shipped by the installed Spreadsheet Dashboard app.
    native_action = Action.browse()
    action_xmlids = ModelData.search([
        ("module", "=", "spreadsheet_dashboard"),
        ("model", "=", "ir.actions.client"),
    ])
    candidates = Action.browse(action_xmlids.mapped("res_id")).exists()
    candidates = candidates.filtered(
        lambda item: "dashboard" in (item.tag or "").lower()
        or "dashboard" in (item.name or "").lower()
    )
    if candidates:
        native_action = candidates.sorted(
            key=lambda item: (
                0 if "spreadsheet_dashboard" in (item.tag or "").lower() else 1,
                0 if "dashboard" in (item.name or "").lower() else 1,
                item.id,
            )
        )[:1]

    # Remove any lingering link to the old OWL action before deleting it.
    if custom_action:
        menus_using_custom = Menu.search([
            ("action", "=", "ir.actions.client,%s" % custom_action.id),
        ])
    else:
        menus_using_custom = Menu.browse()

    target_menus = menus_using_custom
    if root_menu:
        target_menus |= root_menu
    if dashboard_menu:
        target_menus |= dashboard_menu
    if native_action:
        if root_menu:
            root_menu.write({
                "name": "Dashboards",
                "action": "ir.actions.client,%s" % native_action.id,
            })
        if dashboard_menu:
            dashboard_menu.write({
                "name": "Dashboard",
                "action": "ir.actions.client,%s" % native_action.id,
            })
        elif menus_using_custom:
            menus_using_custom.write({
                "action": "ir.actions.client,%s" % native_action.id,
            })
    else:
        # Safe fallback: never leave an app menu pointing at the removed custom OWL action.
        target_menus.write({"action": False})
        _logger.warning(
            "Could not identify the native Spreadsheet Dashboard client action. "
            "Removed stale OWL menu actions; inspect the Dashboards menu after upgrade."
        )

    if root_menu:
        intended_groups = [
            env.ref("base.group_system").id,
            env.ref("school_system.group_school_admin").id,
        ]
        root_menu.write({"group_ids": [(6, 0, intended_groups)]})
    if dashboard_menu:
        intended_groups = [
            env.ref("base.group_system").id,
            env.ref("school_system.group_school_admin").id,
        ]
        dashboard_menu.write({"group_ids": [(6, 0, intended_groups)]})

    if custom_action and not Menu.search_count([
        ("action", "=", "ir.actions.client,%s" % custom_action.id),
    ]):
        custom_action.unlink()

    # Refresh the native workbook immediately; the hourly cron maintains it afterwards.
    env["spreadsheet.dashboard"].sudo()._cron_refresh_product_business_overview()
