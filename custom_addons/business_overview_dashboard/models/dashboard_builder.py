# -*- coding: utf-8 -*-
import logging
from collections import defaultdict
from datetime import date, datetime

from dateutil.relativedelta import relativedelta

from odoo import fields, models

_logger = logging.getLogger(__name__)


class BusinessOverviewDashboardBuilder(models.AbstractModel):
    """Build the workbook displayed by Odoo's native Spreadsheet Dashboard.

    The figures are derived only from products linked by enroll_system's
    enroll.major.book.product_tmpl_id relation. Amounts use account.move.line
    balance, i.e. company currency and posted accounting values.
    """

    _name = "business.overview.dashboard.builder"
    _description = "Native Business Overview Dashboard Workbook Builder"

    def _company_ids(self):
        # Keep currencies comparable: this view is scoped to the active company.
        return [self.env.company.id]

    def _safe_read_group(self, model_name, domain, groupby, aggregates):
        """Return grouped values without making the whole dashboard fail.

        _read_group keeps aggregation in PostgreSQL and respects the current
        user's access rights and record rules.
        """
        try:
            model = self.env[model_name]
            if not model.has_access("read"):
                return []
            return model._read_group(domain, groupby, aggregates)
        except Exception:
            _logger.exception("Business Overview could not read %s", model_name)
            return []

    def _safe_count(self, model_name, domain):
        try:
            model = self.env[model_name]
            if not model.has_access("read"):
                return 0
            return model.search_count(domain)
        except Exception:
            _logger.exception("Business Overview could not count %s", model_name)
            return 0

    @staticmethod
    def _number(value):
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _month_key(value):
        """Normalize Odoo's date:month group key to YYYY-MM."""
        if isinstance(value, datetime):
            return value.strftime("%Y-%m")
        if isinstance(value, date):
            return value.strftime("%Y-%m")
        if isinstance(value, (tuple, list)) and value:
            value = value[0]
        if not value:
            return None
        value = str(value)
        # Odoo date:month group keys are normally YYYY-MM or YYYY-MM-DD.
        if len(value) >= 7 and value[4:5] == "-":
            return value[:7]
        for fmt in ("%B %Y", "%b %Y"):
            try:
                return datetime.strptime(value, fmt).strftime("%Y-%m")
            except ValueError:
                continue
        return None

    @staticmethod
    def _product_tuple(product):
        """Return (id, display name) from a many2one group value."""
        if not product:
            return False, "Unknown product"
        if hasattr(product, "id"):
            return product.id, product.display_name
        if isinstance(product, (tuple, list)) and product:
            return product[0], product[1] if len(product) > 1 else str(product[0])
        return False, str(product)

    def _sales_product_groups(self, move_type):
        domain = [
            ("company_id", "in", self._company_ids()),
            ("move_id.state", "=", "posted"),
            ("move_id.move_type", "=", move_type),
            ("display_type", "=", "product"),
            ("product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ]
        return self._safe_read_group(
            "account.move.line", domain, ["product_id"], ["balance:sum", "quantity:sum"]
        )

    def _monthly_groups(self, domain):
        return self._safe_read_group(
            "account.move.line", domain, ["date:month"], ["balance:sum"]
        )

    def _build_dashboard_snapshot(self, dashboard):
        """Return a valid o-spreadsheet snapshot for Odoo's native dashboard."""
        company_ids = self._company_ids()
        line_base = [
            ("company_id", "in", company_ids),
            ("move_id.state", "=", "posted"),
            ("display_type", "=", "product"),
            ("product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ]
        vendor_base = line_base + [("move_id.move_type", "in", ["in_invoice", "in_refund"])]

        # Sales: posted customer invoices less posted customer credit notes.
        invoice_groups = self._sales_product_groups("out_invoice")
        refund_groups = self._sales_product_groups("out_refund")
        sales_by_product = defaultdict(lambda: {"id": 0, "name": "", "revenue": 0.0, "qty": 0.0})
        for groups, sign in ((invoice_groups, 1.0), (refund_groups, -1.0)):
            for product, balance, quantity in groups:
                product_id, product_name = self._product_tuple(product)
                if not product_id:
                    continue
                entry = sales_by_product[product_id]
                entry["id"] = product_id
                entry["name"] = product_name
                # Customer invoice income lines are credits (negative balance).
                # Credit notes reverse that sign; -balance gives net revenue.
                entry["revenue"] += -self._number(balance)
                entry["qty"] += sign * self._number(quantity)

        sales_revenue = sum(item["revenue"] for item in sales_by_product.values())
        net_units_sold = sum(item["qty"] for item in sales_by_product.values())

        # Purchases: posted vendor bills less posted vendor credit notes,
        # measured in company currency from the accounting line balance.
        vendor_groups = self._safe_read_group(
            "account.move.line", vendor_base, ["product_id"], ["balance:sum", "quantity:sum"]
        )
        vendor_bill_spend = sum(self._number(row[1]) for row in vendor_groups)

        # Inventory: actual quantities in internal stock locations for linked products.
        quant_domain = [
            ("company_id", "in", company_ids),
            ("location_id.usage", "=", "internal"),
            ("product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ]
        quant_groups = self._safe_read_group(
            "stock.quant", quant_domain, ["product_id"], ["quantity:sum", "reserved_quantity:sum"]
        )
        stock_by_product = {}
        for product, quantity, reserved in quant_groups:
            product_id, product_name = self._product_tuple(product)
            if not product_id:
                continue
            stock_by_product[product_id] = {
                "name": product_name,
                "on_hand": self._number(quantity),
                "reserved": self._number(reserved),
                "available": self._number(quantity) - self._number(reserved),
            }
        on_hand_total = sum(item["on_hand"] for item in stock_by_product.values())
        reserved_total = sum(item["reserved"] for item in stock_by_product.values())
        available_total = on_hand_total - reserved_total

        # Header counts include only posted documents carrying the linked products.
        invoice_count = self._safe_count("account.move", [
            ("company_id", "in", company_ids),
            ("state", "=", "posted"),
            ("move_type", "=", "out_invoice"),
            ("invoice_line_ids.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        vendor_bill_count = self._safe_count("account.move", [
            ("company_id", "in", company_ids),
            ("state", "=", "posted"),
            ("move_type", "=", "in_invoice"),
            ("invoice_line_ids.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        purchase_order_count = self._safe_count("purchase.order", [
            ("company_id", "in", company_ids),
            ("state", "in", ["purchase", "done"]),
            ("order_line.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        linked_product_count = self._safe_count("enroll.major.book", [
            ("product_tmpl_id", "!=", False),
        ])

        # Build rolling 12-month series using posted invoice and bill lines.
        today = fields.Date.context_today(self)
        first_month = today.replace(day=1) - relativedelta(months=11)
        month_starts = [first_month + relativedelta(months=i) for i in range(12)]
        month_keys = [item.strftime("%Y-%m") for item in month_starts]
        sales_month_domain = line_base + [("move_id.move_type", "in", ["out_invoice", "out_refund"])]
        purchase_month_domain = line_base + [("move_id.move_type", "in", ["in_invoice", "in_refund"])]
        sales_month_groups = self._monthly_groups(sales_month_domain)
        purchase_month_groups = self._monthly_groups(purchase_month_domain)
        sales_months = defaultdict(float)
        purchase_months = defaultdict(float)
        for group, total in sales_month_groups:
            key = self._month_key(group)
            if key:
                sales_months[key] += -self._number(total)
        for group, total in purchase_month_groups:
            key = self._month_key(group)
            if key:
                purchase_months[key] += self._number(total)

        top_products = sorted(
            sales_by_product.values(), key=lambda item: item["revenue"], reverse=True
        )[:10]
        # Also include in-stock products even if they have no sales yet.
        stock_rows = sorted(
            stock_by_product.values(), key=lambda item: item["on_hand"], reverse=True
        )[:10]

        currency = self.env.company.currency_id
        currency_name = currency.name or "Company Currency"
        currency_symbol = currency.symbol or currency_name

        def currency_text(amount):
            return "%s %s" % (currency_symbol, format(amount, ",.2f"))

        def qty_text(amount):
            if abs(amount - round(amount)) < 0.000001:
                return format(int(round(amount)), ",")
            return format(amount, ",.2f")

        # Start from Odoo's own empty workbook scaffold so locale and workbook
        # version are supplied by the installed spreadsheet module.
        snapshot = dashboard._empty_spreadsheet_data()
        snapshot.setdefault("revisionId", "START_REVISION")
        snapshot.setdefault("settings", {})
        snapshot["styles"] = {
            # A restrained navy / slate palette with blue, teal, and amber accents.
            "1": {"bold": True, "fontSize": 24, "textColor": "#0F172A"},
            "2": {"fontSize": 10, "textColor": "#64748B"},
            "3": {"bold": True, "fontSize": 9, "textColor": "#475569", "fillColor": "#EEF2F7"},
            "4": {"bold": True, "fontSize": 18, "textColor": "#0F172A", "fillColor": "#F8FAFC"},
            "5": {"bold": True, "fontSize": 12, "textColor": "#1D4ED8", "fillColor": "#EAF1FB"},
            "6": {"bold": True, "fontSize": 10, "textColor": "#FFFFFF", "fillColor": "#1E3A8A"},
            "7": {"fontSize": 9, "textColor": "#64748B"},
        }

        # Six consistently sized KPI cards in each of two rows.
        kpi_cards = [
            ("A", "C", "NET PRODUCT SALES (UNTAXED)", currency_text(sales_revenue)),
            ("D", "F", "CUSTOMER INVOICES", format(invoice_count, ",")),
            ("G", "I", "NET UNITS SOLD", qty_text(net_units_sold)),
            ("J", "L", "VENDOR BILL SPEND", currency_text(vendor_bill_spend)),
            ("M", "O", "PURCHASE ORDERS", format(purchase_order_count, ",")),
            ("P", "R", "LINKED CATALOGUE ITEMS", format(linked_product_count, ",")),
            ("A", "C", "STOCK ON HAND", qty_text(on_hand_total)),
            ("D", "F", "RESERVED STOCK", qty_text(reserved_total)),
            ("G", "I", "AVAILABLE STOCK", qty_text(available_total)),
            ("J", "L", "POSTED VENDOR BILLS", format(vendor_bill_count, ",")),
            ("M", "O", "REPORTING PERIOD", "Rolling 12 months"),
            ("P", "R", "COMPANY CURRENCY", currency_name),
        ]

        dashboard_cells = {
            "A1": "PRODUCT BUSINESS OVERVIEW",
            "A2": "A live view of linked catalogue sales, purchasing, and stock • %s • %s" % (
                self.env.company.display_name, currency_name
            ),
            "A12": "SALES & SPENDING TREND",
            "A30": "PRODUCT PERFORMANCE",
            "J30": "STOCK AVAILABILITY",
            "A50": "REPORTING NOTES",
            "A51": "Sales and vendor bill spend use posted product lines, exclude tax, and are net of customer or vendor credit notes.",
            "A52": "Stock shows quantities across internal locations. Available stock = on hand − reserved. Scope: products linked through the Supplies catalogue.",
            "A53": "Last refreshed: %s UTC • Figures are scoped to the active company." % fields.Datetime.now().strftime("%Y-%m-%d %H:%M"),
        }

        merges = [
            "A1:R1", "A2:R2", "A12:R12", "A30:I30", "J30:R30",
            "A50:R50", "A51:R51", "A52:R52", "A53:R53",
        ]
        style_ranges = {"A1:R1": 1, "A2:R2": 2, "A12:R12": 5,
                        "A30:I30": 5, "J30:R30": 5, "A50:R50": 6,
                        "A51:R51": 7, "A52:R52": 7, "A53:R53": 7}
        for index, (start_col, end_col, label, value) in enumerate(kpi_cards):
            label_row = 4 if index < 6 else 8
            value_row = label_row + 1
            label_range = "%s%d:%s%d" % (start_col, label_row, end_col, label_row)
            value_range = "%s%d:%s%d" % (start_col, value_row, end_col, value_row + 1)
            merges.extend([label_range, value_range])
            dashboard_cells["%s%d" % (start_col, label_row)] = label
            dashboard_cells["%s%d" % (start_col, value_row)] = value
            style_ranges[label_range] = 3
            style_ranges[value_range] = 4

        sheet = snapshot["sheets"][0]
        sheet.update({
            "id": "sheet1",
            "name": "Overview",
            "colNumber": 18,
            "rowNumber": 54,
            "rows": {},
            "cols": {},
            "merges": merges,
            "cells": dashboard_cells,
            "styles": style_ranges,
            "formats": {},
            "borders": {},
            "conditionalFormats": [],
            "dataValidationRules": [],
            "figures": [
                {
                    "id": "business-sales-purchases-trend",
                    "tag": "chart", "col": 0, "row": 13,
                    "offset": {"x": 0, "y": 0}, "width": 1420, "height": 300,
                    "data": {
                        "type": "line", "dataSetsHaveTitle": True,
                        "background": "#FFFFFF",
                        "dataSets": [
                            {"dataRange": "Data!B2:B13", "yAxisId": "y", "label": "Net Sales", "backgroundColor": "#2563EB"},
                            {"dataRange": "Data!C2:C13", "yAxisId": "y", "label": "Vendor Bills", "backgroundColor": "#F59E0B"},
                        ],
                        "legendPosition": "top", "labelRange": "Data!A2:A13",
                        "title": {"text": "Monthly Sales vs Vendor Bill Spend", "bold": True, "fontSize": 14, "align": "left"},
                        "stacked": False, "aggregated": False, "humanizeLargeNumbers": True,
                    },
                },
                {
                    "id": "business-top-products",
                    "tag": "chart", "col": 0, "row": 31,
                    "offset": {"x": 0, "y": 0}, "width": 700, "height": 300,
                    "data": {
                        "type": "bar", "dataSetsHaveTitle": True,
                        "background": "#FFFFFF",
                        "dataSets": [{"dataRange": "Data!F2:F11", "yAxisId": "y", "label": "Net sales", "backgroundColor": "#2563EB"}],
                        "legendPosition": "none", "labelRange": "Data!E2:E11",
                        "title": {"text": "Top Products by Net Sales", "bold": True, "fontSize": 14, "align": "left"},
                        "stacked": False, "aggregated": False, "humanizeLargeNumbers": True,
                    },
                },
                {
                    "id": "business-product-stock",
                    "tag": "chart", "col": 9, "row": 31,
                    "offset": {"x": 0, "y": 0}, "width": 700, "height": 300,
                    "data": {
                        "type": "bar", "dataSetsHaveTitle": True,
                        "background": "#FFFFFF",
                        "dataSets": [
                            {"dataRange": "Data!L2:L11", "yAxisId": "y", "label": "On hand", "backgroundColor": "#0D9488"},
                            {"dataRange": "Data!M2:M11", "yAxisId": "y", "label": "Reserved", "backgroundColor": "#F59E0B"},
                            {"dataRange": "Data!N2:N11", "yAxisId": "y", "label": "Available", "backgroundColor": "#2563EB"},
                        ],
                        "legendPosition": "top", "labelRange": "Data!K2:K11",
                        "title": {"text": "On-hand, Reserved & Available by Product", "bold": True, "fontSize": 14, "align": "left"},
                        "stacked": False, "aggregated": False, "humanizeLargeNumbers": True,
                    },
                },
            ],
            "tables": [],
            "areGridLinesVisible": False,
            "isVisible": True,
            "headerGroups": {"ROW": [], "COL": []},
            "panes": {"xSplit": 0, "ySplit": 0},
        })

        data_cells = {
            "A1": "Month", "B1": "Net Sales (%s)" % currency_name, "C1": "Vendor Bills (%s)" % currency_name,
            "E1": "Top Product", "F1": "Net Sales (%s)" % currency_name, "G1": "Net Units Sold",
            "K1": "Stock Product", "L1": "On Hand", "M1": "Reserved", "N1": "Available",
        }
        for index, month in enumerate(month_keys, start=2):
            data_cells["A%d" % index] = month_starts[index - 2].strftime("%b %Y")
            data_cells["B%d" % index] = str(round(sales_months.get(month, 0.0), 2))
            data_cells["C%d" % index] = str(round(purchase_months.get(month, 0.0), 2))
        for row_index in range(2, 12):
            product_index = row_index - 2
            if product_index < len(top_products):
                product = top_products[product_index]
                name = product["name"]
                amount = product["revenue"]
                qty = product["qty"]
            else:
                name, amount, qty = "—", 0.0, 0.0
            data_cells["E%d" % row_index] = name
            data_cells["F%d" % row_index] = str(round(amount, 2))
            data_cells["G%d" % row_index] = qty_text(qty)
            stock = stock_rows[product_index] if product_index < len(stock_rows) else None
            data_cells["K%d" % row_index] = stock["name"] if stock else "—"
            data_cells["L%d" % row_index] = str(round(stock["on_hand"], 2)) if stock else "0"
            data_cells["M%d" % row_index] = str(round(stock["reserved"], 2)) if stock else "0"
            data_cells["N%d" % row_index] = str(round(stock["available"], 2)) if stock else "0"

        data_sheet = {
            "id": "sheet2", "name": "Data", "colNumber": 16, "rowNumber": 20,
            "rows": {}, "cols": {}, "merges": [], "cells": data_cells,
            "styles": {"A1:C1": 6, "E1:G1": 6, "K1:N1": 6}, "formats": {}, "borders": {},
            "conditionalFormats": [], "dataValidationRules": [], "figures": [], "tables": [],
            "areGridLinesVisible": True, "isVisible": True,
            "headerGroups": {"ROW": [], "COL": []}, "panes": {"xSplit": 0, "ySplit": 0},
        }
        snapshot["sheets"].append(data_sheet)
        return snapshot
    def _build_snapshot_for_dashboard(self):
        dashboard = self.env.ref(
            "business_overview_dashboard.dashboard_product_business_overview",
            raise_if_not_found=False,
        )
        if not dashboard:
            return False
        return self._build_dashboard_snapshot(dashboard)
