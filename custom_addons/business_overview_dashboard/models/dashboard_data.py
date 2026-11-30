# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import date, datetime

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError


class BusinessOverviewDashboardData(models.AbstractModel):
    _name = "business.overview.dashboard.data"
    _description = "Business Overview Dashboard Data"

    def _safe_read_group(self, model_name, domain, groupby, aggregates):
        """Read an aggregate without converting failures into false zeroes."""
        model = self.env[model_name]
        model.check_access("read")
        return model._read_group(domain, groupby, aggregates)

    def _safe_count(self, model_name, domain):
        """Count records while allowing access or model errors to reach the UI."""
        model = self.env[model_name]
        model.check_access("read")
        return model.search_count(domain)

    @staticmethod
    def _number(value):
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _product_tuple(product):
        if not product:
            return False, "Unknown product"
        if hasattr(product, "id"):
            return product.id, product.display_name
        if isinstance(product, (tuple, list)) and product:
            return product[0], product[1] if len(product) > 1 else str(product[0])
        return False, str(product)

    @staticmethod
    def _month_key(value):
        if isinstance(value, (datetime, date)):
            return value.strftime("%Y-%m")
        if isinstance(value, (tuple, list)) and value:
            value = value[0]
        if not value:
            return None
        value = str(value)
        if len(value) >= 7 and value[4:5] == "-":
            return value[:7]
        for fmt in ("%B %Y", "%b %Y"):
            try:
                return datetime.strptime(value, fmt).strftime("%Y-%m")
            except ValueError:
                continue
        return None

    @api.model
    def get_dashboard_data(self):
        """Return the data consumed by the OWL dashboard.

        Financial and stock aggregates are restricted to Odoo administrators,
        matching the original Spreadsheet Dashboard record's access group.
        All reads remain in the current user's environment (no sudo).
        """
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(self.env._("You do not have access to the Business Overview dashboard."))

        company = self.env.company
        company_ids = [company.id]
        line_base = [
            ("company_id", "in", company_ids),
            ("move_id.state", "=", "posted"),
            ("display_type", "=", "product"),
            ("product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ]
        sales_base = line_base + [("move_id.move_type", "in", ["out_invoice", "out_refund"])]
        vendor_base = line_base + [("move_id.move_type", "in", ["in_invoice", "in_refund"])]

        # Net sales: invoice income balances are negative; credit notes reverse them.
        sales_groups = self._safe_read_group(
            "account.move.line", sales_base, ["product_id"], ["balance:sum", "quantity:sum"]
        )
        sales_by_product = defaultdict(lambda: {"name": "", "revenue": 0.0, "units": 0.0})
        for product, balance, quantity in sales_groups:
            product_id, product_name = self._product_tuple(product)
            if not product_id:
                continue
            item = sales_by_product[product_id]
            item["name"] = product_name
            item["revenue"] += -self._number(balance)

        invoice_groups = self._safe_read_group(
            "account.move.line", line_base + [("move_id.move_type", "=", "out_invoice")],
            ["product_id"], ["quantity:sum"],
        )
        refund_groups = self._safe_read_group(
            "account.move.line", line_base + [("move_id.move_type", "=", "out_refund")],
            ["product_id"], ["quantity:sum"],
        )
        for groups, sign in ((invoice_groups, 1.0), (refund_groups, -1.0)):
            for product, quantity in groups:
                product_id, _product_name = self._product_tuple(product)
                if product_id:
                    sales_by_product[product_id]["units"] += sign * self._number(quantity)

        sales_revenue = sum(item["revenue"] for item in sales_by_product.values())
        units_sold = sum(item["units"] for item in sales_by_product.values())
        top_products = sorted(
            sales_by_product.values(), key=lambda item: item["revenue"], reverse=True
        )[:8]

        # Vendor bills less vendor credit notes, using posted accounting balances.
        vendor_groups = self._safe_read_group(
            "account.move.line", vendor_base, ["product_id"], ["balance:sum"]
        )
        purchase_spend = sum(self._number(row[1]) for row in vendor_groups)

        # Stock quantities across internal locations for linked catalogue products.
        quant_domain = [
            ("company_id", "in", company_ids),
            ("location_id.usage", "=", "internal"),
            ("product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ]
        quant_groups = self._safe_read_group(
            "stock.quant", quant_domain, ["product_id"],
            ["quantity:sum", "reserved_quantity:sum"],
        )
        stock_by_product = {}
        for product, quantity, reserved in quant_groups:
            product_id, product_name = self._product_tuple(product)
            if not product_id:
                continue
            on_hand = self._number(quantity)
            reserved_qty = self._number(reserved)
            stock_by_product[product_id] = {
                "name": product_name,
                "onHand": on_hand,
                "reserved": reserved_qty,
                "available": on_hand - reserved_qty,
            }
        on_hand_total = sum(item["onHand"] for item in stock_by_product.values())
        reserved_total = sum(item["reserved"] for item in stock_by_product.values())
        available_total = on_hand_total - reserved_total
        stock_products = sorted(
            stock_by_product.values(), key=lambda item: item["onHand"], reverse=True
        )[:8]

        invoice_count = self._safe_count("account.move", [
            ("company_id", "in", company_ids), ("state", "=", "posted"),
            ("move_type", "=", "out_invoice"),
            ("invoice_line_ids.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        vendor_bill_count = self._safe_count("account.move", [
            ("company_id", "in", company_ids), ("state", "=", "posted"),
            ("move_type", "=", "in_invoice"),
            ("invoice_line_ids.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        purchase_order_count = self._safe_count("purchase.order", [
            ("company_id", "in", company_ids), ("state", "in", ["purchase", "done"]),
            ("order_line.product_id.product_tmpl_id.enroll_major_book_ids", "!=", False),
        ])
        linked_product_count = self._safe_count("enroll.major.book", [
            ("product_tmpl_id", "!=", False),
        ])

        # Rolling 12 calendar months, including the current month.
        today = fields.Date.context_today(self)
        first_month = today.replace(day=1) - relativedelta(months=11)
        month_starts = [first_month + relativedelta(months=index) for index in range(12)]
        month_keys = [month.strftime("%Y-%m") for month in month_starts]
        sales_month_groups = self._safe_read_group(
            "account.move.line", sales_base, ["date:month"], ["balance:sum"]
        )
        purchase_month_groups = self._safe_read_group(
            "account.move.line", vendor_base, ["date:month"], ["balance:sum"]
        )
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

        currency = company.currency_id
        return {
            "company": company.display_name,
            "currencyName": currency.name or "Company Currency",
            "currencySymbol": currency.symbol or currency.name or "",
            "currencyPosition": currency.position or "before",
            "currencyDecimals": currency.decimal_places,
            "periodLabel": "%s ? %s" % (month_starts[0].strftime("%b %Y"), today.strftime("%b %Y")),
            "lastRefreshed": fields.Datetime.now().strftime("%Y-%m-%d %H:%M UTC"),
            "metrics": {
                "salesRevenue": sales_revenue,
                "invoiceCount": invoice_count,
                "unitsSold": units_sold,
                "purchaseSpend": purchase_spend,
                "purchaseOrderCount": purchase_order_count,
                "linkedProductCount": linked_product_count,
                "onHand": on_hand_total,
                "reserved": reserved_total,
                "available": available_total,
                "vendorBillCount": vendor_bill_count,
            },
            "monthly": [
                {
                    "label": month.strftime("%b"),
                    "year": month.strftime("%y"),
                    "sales": sales_months.get(key, 0.0),
                    "purchases": purchase_months.get(key, 0.0),
                }
                for month, key in zip(month_starts, month_keys)
            ],
            "topProducts": top_products,
            "stockProducts": stock_products,
        }
