/** @odoo-module **/
/*
 * La Recaída Bar — panel de auditoría de solo lectura en la consola.
 *
 * Extiende la consola de encargado existente: agrega la pestaña "Auditoría",
 * pide los datos al servidor (`pos.config.lr_audit_panel`) y no expone ninguna
 * acción de escritura. Un fallo aquí nunca debe tumbar el cobro: todo error se
 * muestra dentro del panel.
 */

import { patch } from "@web/core/utils/patch";
import { LrAdminScreen } from "@la_recaida_pos_admin/js/admin_screen";

const AUDIT_TAB = { key: "auditoria", label: "Auditoría" };

patch(LrAdminScreen.prototype, {
    setup() {
        super.setup();
        this.tabs = [...this.tabs, AUDIT_TAB];
        Object.assign(this.state, {
            audit: null,
            auditLoading: false,
            auditError: "",
            auditPeriod: "today",
            auditExporting: "",
        });
    },

    async _init() {
        await super._init();
        if (this.state.canAccess && !this.state.canView) {
            // Un auditor sin permiso de consola entra directo a su pestaña.
            this.tabs = [AUDIT_TAB];
            this.state.tab = "auditoria";
        }
        if (this.state.tab === "auditoria") {
            await this.loadAudit();
        }
    },

    async refresh() {
        await super.refresh();
        if (this.state.tab === "auditoria") {
            await this.loadAudit();
        }
    },

    async setTab(tab) {
        await super.setTab(tab);
        if (tab === "auditoria") {
            await this.loadAudit();
        }
    },

    async loadAudit() {
        if (!this.orm || !this.pos.config?.id) {
            return;
        }
        this.state.auditLoading = true;
        this.state.auditError = "";
        try {
            this.state.audit = await this.orm.call("pos.config", "lr_audit_panel", [
                this.pos.config.id,
                this.state.auditPeriod,
            ]);
        } catch (error) {
            this.state.audit = null;
            this.state.auditError = this._errorMessage(error);
        } finally {
            this.state.auditLoading = false;
        }
    },

    setAuditPeriod(period) {
        if (this.state.auditPeriod === period) {
            return;
        }
        this.state.auditPeriod = period;
        this.loadAudit();
    },

    exportAuditCsv() {
        return this._exportAudit("csv");
    },

    exportAuditPdf() {
        return this._exportAudit("pdf");
    },

    async _exportAudit(kind) {
        if (!this.orm || !this.pos.config?.id || this.state.auditExporting) {
            return;
        }
        // El servidor arma el archivo con el mismo periodo que muestra el panel:
        // la descarga respeta Hoy / Semana / Mes sin salir del POS.
        this.state.auditExporting = kind;
        try {
            const result = await this.orm.call(
                "pos.config",
                `lr_audit_export_${kind}`,
                [this.pos.config.id, this.state.auditPeriod]
            );
            const bytes = Uint8Array.from(atob(result.content), (char) =>
                char.charCodeAt(0)
            );
            this.downloadBlob(bytes, result.filename, result.mimetype);
            this.pos.notification.add(
                `Auditoría exportada (${result.count} eventos).`,
                { type: "success" }
            );
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        } finally {
            this.state.auditExporting = "";
        }
    },

    auditSeverityLabel(severity) {
        if (severity === "critical") {
            return "Crítico";
        }
        if (severity === "warn") {
            return "Advertencia";
        }
        return "Informativo";
    },
});
