/** @odoo-module **/

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

export class LrAuditDashboard extends Component {
    static template = "la_recaida_audit.Dashboard";

    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.role = this.props.action.context?.lr_dashboard_role || "manager";
        this.state = proxy({
            loading: true,
            error: "",
            period: this.role === "owner" ? "month" : "today",
            data: null,
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call("lr.audit.dashboard", "lr_dashboard", [
                this.role,
                this.state.period,
            ]);
        } catch (error) {
            this.state.error = error.message || String(error);
        } finally {
            this.state.loading = false;
        }
    }

    setPeriod(period) {
        if (this.state.period === period) {
            return;
        }
        this.state.period = period;
        this.load();
    }

    fmt(value) {
        return Number(value || 0).toFixed(2);
    }

    pct(value) {
        return `${Number(value || 0).toFixed(1)}%`;
    }
}

registry.category("actions").add("lr_audit_dashboard", LrAuditDashboard);
