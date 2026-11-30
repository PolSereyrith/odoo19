/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class BusinessOverviewDashboard extends Component {
    static template = "business_overview_dashboard.BusinessOverviewDashboard";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({ data: null, loading: true, error: null });
        onWillStart(() => this.loadDashboard());
    }

    async loadDashboard() {
        this.state.loading = true;
        this.state.error = null;
        try {
            this.state.data = await this.orm.call(
                "business.overview.dashboard.data",
                "get_dashboard_data",
                []
            );
        } catch (error) {
            this.state.error = error?.data?.message || error?.message || "The dashboard data could not be loaded.";
            this.notification.add("Business Overview could not be refreshed.", {
                type: "danger",
            });
        } finally {
            this.state.loading = false;
        }
    }

    get metrics() {
        return this.state.data?.metrics || {};
    }

    get monthlyBars() {
        const rows = this.state.data?.monthly || [];
        const maxValue = Math.max(1, ...rows.flatMap((row) => [row.sales, row.purchases]));
        return rows.map((row) => ({
            ...row,
            salesHeight: Math.max(2, (row.sales / maxValue) * 142),
            purchaseHeight: Math.max(2, (row.purchases / maxValue) * 142),
        }));
    }

    get products() {
        const rows = this.state.data?.topProducts || [];
        const maxValue = Math.max(1, ...rows.map((row) => row.revenue));
        return rows.map((row) => ({
            ...row,
            width: Math.max(2, (row.revenue / maxValue) * 100),
        }));
    }

    get stockProducts() {
        return this.state.data?.stockProducts || [];
    }

    get reservedPercent() {
        const onHand = this.metrics.onHand || 0;
        return onHand ? Math.min(100, ((this.metrics.reserved || 0) / onHand) * 100) : 0;
    }

    get availablePercent() {
        return Math.max(0, 100 - this.reservedPercent);
    }

    formatNumber(value, digits = 0) {
        return new Intl.NumberFormat(undefined, {
            maximumFractionDigits: digits,
            minimumFractionDigits: 0,
        }).format(value || 0);
    }

    formatCurrency(value) {
        const data = this.state.data || {};
        const amount = this.formatNumber(value, data.currencyDecimals ?? 2);
        const symbol = data.currencySymbol || data.currencyName || "";
        return data.currencyPosition === "after" ? `${amount} ${symbol}` : `${symbol} ${amount}`;
    }

    async refresh() {
        await this.loadDashboard();
        if (!this.state.error) {
            this.notification.add("Business Overview updated.", { type: "success" });
        }
    }
}

registry.category("actions").add(
    "business_overview_dashboard.owl_action",
    BusinessOverviewDashboard
);
