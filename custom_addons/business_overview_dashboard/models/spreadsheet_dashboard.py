# -*- coding: utf-8 -*-
import base64
import json
import logging

from odoo import models

_logger = logging.getLogger(__name__)


class SpreadsheetDashboard(models.Model):
    _inherit = "spreadsheet.dashboard"

    def _cron_refresh_product_business_overview(self):
        dashboard = self.env.ref(
            "business_overview_dashboard.dashboard_product_business_overview",
            raise_if_not_found=False,
        )
        if not dashboard:
            return
        try:
            # Dashboard visibility is controlled by its group_ids; cron uses
            # sudo so the native workbook snapshot is ready when users open it.
            snapshot = self.env["business.overview.dashboard.builder"].sudo()._build_dashboard_snapshot(dashboard)
            data = base64.b64encode(json.dumps(snapshot).encode("utf-8"))
            dashboard.sudo().write({"spreadsheet_binary_data": data})
        except Exception:
            _logger.exception("Could not refresh stored Product Business Overview workbook")
