/** @odoo-module **/
/*
 * La Recaída Bar — consola de encargado dentro del POS.
 *
 * Fase 1: lectura completa del POS (turno, ventas, salón, carta,
 * impresoras, cobros, personal, ajustes y sistema) sin salir a Odoo.
 * Las escrituras se añaden por sección en las fases siguientes y siempre
 * pasan por `pos.config.lr_admin_*` con validación de permisos.
 */

import { Component, onMounted, onWillUpdateProps, proxy, t, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { errorMessage, toInt as toIntValue } from "@la_recaida_base/js/utils";

const TABS = [
    { key: "resumen", label: "Resumen" },
    { key: "salon", label: "Salón" },
    { key: "carta", label: "Carta" },
    { key: "impresion", label: "Impresión" },
    { key: "cobros", label: "Cobros" },
    { key: "personal", label: "Personal" },
    { key: "reportes", label: "Reportes" },
    { key: "ajustes", label: "Ajustes" },
    { key: "sistema", label: "Sistema" },
];

export class LrAdminScreen extends Component {
    static template = "la_recaida_pos_admin.LrAdminScreen";
    static storeOnOrder = false;
    props = useProps({ tab: t.string() });

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this.tabs = TABS;
        this.state = proxy({
            tab: this.props.tab || "resumen",
            data: null,
            loading: true,
            error: "",
            canAccess: false,
            canView: false,
            canManage: false,
            printerOpen: false,
            printerDraft: this.blankPrinter(),
            receiptOpen: false,
            receiptDraft: this.blankReceiptPrinter(),
            reservations: null,
            reservationsLoading: false,
            reservationsError: "",
            reservationOpen: false,
            reservationDraft: this.blankReservation(),
            reservationSaving: false,
            categorySaving: 0,
            reports: null,
            reportsPeriod: "today",
            reportsLoading: false,
            reportsError: "",
            config: null,
            configLoading: false,
            configError: "",
            configSaving: false,
            system: null,
            systemLoading: false,
            systemError: "",
            systemQuery: "",
            drawerEmployeeId: "",
            drawerCounted: "",
            drawerBusy: false,
            drawerError: "",
            depositDrafts: {},
            depositBusy: false,
        });
        onMounted(() => this._init());
        onWillUpdateProps((nextProps) => {
            if (nextProps.tab && nextProps.tab !== this.state.tab) {
                this.state.tab = nextProps.tab;
            }
        });
    }

    async _init() {
        try {
            if (!this.orm) {
                this.state.loading = false;
                this.state.error = "El servicio de datos del POS no está disponible.";
                return;
            }
            // El permiso se pregunta al servidor: el POS no trae los grupos
            // completos y `user.hasGroup` mentía con los encargados.
            const access = await this.orm.call("pos.config", "lr_admin_access", [
                this.pos.config.id,
            ]);
            this.state.canAccess = Boolean(access.can_access);
            this.state.canView = Boolean(access.can_view);
            this.state.canManage = Boolean(access.can_manage);
            if (!this.state.canAccess) {
                this.state.loading = false;
                return;
            }
            if (!this.state.canView) {
                // Entró por un permiso de sección (auditoría), no por la consola.
                this.state.loading = false;
                return;
            }
            await this.load();
            if (this.state.tab === "salon") {
                await this.loadReservations();
                await this.loadChecks();
            }
            if (this.state.tab === "reportes") {
                await this.loadReports();
            }
            if (["ajustes", "impresion"].includes(this.state.tab)) {
                await this.loadConfig();
            }
            if (this.state.tab === "sistema") {
                await this.loadSystem();
            }
        } catch (error) {
            this.state.loading = false;
            this.state.error = this._errorMessage(error);
        }
    }

    toInt(value, fallback = 0) {
        return toIntValue(value, fallback);
    }

    blankReservation() {
        return {
            tableId: 0,
            tableNumber: "",
            partnerName: "",
            partySize: 2,
            startAt: this.defaultReservationStart(),
            phone: "",
            note: "",
            duration: 90,
        };
    }

    defaultReservationStart() {
        const date = new Date(Date.now() + 30 * 60000);
        const pad = (value) => String(value).padStart(2, "0");
        return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
    }

    blankPrinter() {
        return {
            id: null,
            name: "",
            station: "bar",
            conn_type: "network",
            ip: "",
            port: 9100,
            usb_path: "",
            auto_print: true,
            active: true,
        };
    }

    _errorMessage(error) {
        return errorMessage(error, "No se pudo cargar la consola del POS.");
    }

    async load() {
        if (!this.state.canView) {
            this.state.loading = false;
            return;
        }
        if (!this.orm) {
            this.state.loading = false;
            this.state.error = "El servicio de datos del POS no está disponible.";
            return;
        }
        this.state.loading = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call("pos.config", "lr_admin_snapshot", [
                this.pos.config.id,
            ]);
            this.state.canManage = Boolean(this.state.data?.can_manage);
        } catch (error) {
            this.state.data = null;
            this.state.error = this._errorMessage(error);
        } finally {
            this.state.loading = false;
        }
    }

    onDrawerEmployee(ev) {
        this.state.drawerEmployeeId = ev.target.value || "";
    }

    onDrawerCounted(ev) {
        this.state.drawerCounted = ev.target.value || "";
    }

    checklistLabel(item) {
        if (item.ok) {
            return "OK";
        }
        return { error: "Bloquea", warning: "Aviso", info: "Info" }[item.severity] || "Aviso";
    }

    async openDrawer() {
        const employeeId = this.toInt(this.state.drawerEmployeeId, 0);
        if (!employeeId || this.state.drawerBusy) {
            return;
        }
        this.state.drawerBusy = true;
        this.state.drawerError = "";
        try {
            await this.orm.call("pos.config", "lr_open_drawer_for_employee", [
                this.pos.config.id,
                employeeId,
            ]);
            await this.load();
        } catch (error) {
            this.state.drawerError = this._errorMessage(error);
        } finally {
            this.state.drawerBusy = false;
        }
    }

    async closeDrawer() {
        const drawer = this.state.data?.drawer;
        const counted = parseFloat(this.state.drawerCounted);
        if (!drawer?.id || Number.isNaN(counted) || this.state.drawerBusy) {
            return;
        }
        this.state.drawerBusy = true;
        this.state.drawerError = "";
        try {
            await this.orm.call("pos.config", "lr_close_drawer", [
                this.pos.config.id,
                drawer.id,
                counted,
            ]);
            this.state.drawerCounted = "";
            await this.load();
        } catch (error) {
            this.state.drawerError = this._errorMessage(error);
        } finally {
            this.state.drawerBusy = false;
        }
    }

    onDepositInput(ev, sessionId) {
        this.state.depositDrafts[sessionId] = ev.target.value || "";
    }

    async registerDeposit(session) {
        const amount = parseFloat(this.state.depositDrafts[session.id]);
        if (Number.isNaN(amount) || this.state.depositBusy) {
            return;
        }
        this.state.depositBusy = true;
        try {
            await this.orm.call("pos.config", "lr_register_deposit", [
                this.pos.config.id,
                session.id,
                amount,
            ]);
            await this.loadReports();
            await this.load();
        } catch (error) {
            this.state.reportsError = this._errorMessage(error);
        } finally {
            this.state.depositBusy = false;
        }
    }

    async refresh() {
        await this.load();
        if (this.state.tab === "salon") {
            await this.loadReservations();
            await this.loadChecks();
        }
        if (this.state.tab === "reportes") {
            await this.loadReports();
        }
            if (["ajustes", "impresion"].includes(this.state.tab)) {
                await this.loadConfig();
            }
        if (this.state.tab === "sistema") {
            await this.loadSystem();
        }
    }

    async loadSystem() {
        if (!this.orm) {
            return;
        }
        this.state.systemLoading = true;
        this.state.systemError = "";
        try {
            this.state.system = await this.orm.call("pos.config", "lr_system_data", [
                this.pos.config.id,
            ]);
        } catch (error) {
            this.state.system = null;
            this.state.systemError = this._errorMessage(error);
        } finally {
            this.state.systemLoading = false;
        }
    }

    onSystemQuery(ev) {
        this.state.systemQuery = ev.target.value || "";
    }

    filteredAudit() {
        const rows = this.state.system?.audit || [];
        const query = (this.state.systemQuery || "").trim().toLowerCase();
        if (!query) {
            return rows;
        }
        return rows.filter((row) =>
            [row.date, row.user, row.model, row.method, row.record, row.res_id]
                .join(" ")
                .toLowerCase()
                .includes(query)
        );
    }

    async loadConfig() {
        if (!this.orm) {
            return;
        }
        this.state.configLoading = true;
        this.state.configError = "";
        try {
            this.state.config = await this.orm.call("pos.config", "lr_config_data", [
                this.pos.config.id,
            ]);
        } catch (error) {
            this.state.config = null;
            this.state.configError = this._errorMessage(error);
        } finally {
            this.state.configLoading = false;
        }
    }

    setConfigField(field, value) {
        if (this.state.config) {
            this.state.config.values[field] = value;
        }
    }

    ticketLogoUrl() {
        const logo = this.state.config?.values?.custom_logo;
        if (!logo) {
            return "";
        }
        const value = String(logo);
        return value.startsWith("data:") ? value : `data:image/png;base64,${value}`;
    }

    setTicketLogo(ev) {
        const file = ev.target.files?.[0];
        if (!file || !this.state.config) {
            return;
        }
        if (!file.type.startsWith("image/")) {
            this.pos.notification.add("El archivo debe ser una imagen.", { type: "danger" });
            return;
        }
        if (file.size > 2 * 1024 * 1024) {
            this.pos.notification.add("El logo no puede pesar más de 2 MB.", { type: "danger" });
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            this.setConfigField("custom_logo", String(reader.result || ""));
            this.setConfigField("custom_logo_name", file.name || "logo-ticket.png");
        };
        reader.readAsDataURL(file);
        ev.target.value = "";
    }

    clearTicketLogo() {
        this.setConfigField("custom_logo", "");
        this.setConfigField("custom_logo_name", "");
    }

    setConfigMulti(field, ev) {
        if (!this.state.config) {
            return;
        }
        this.state.config.values[field] = Array.from(ev.target.selectedOptions).map(
            (option) => Number(option.value)
        );
    }

    configSelected(field, id) {
        return (this.state.config?.values[field] || []).includes(id);
    }

    toggleChecklist(key) {
        if (this.state.config) {
            this.state.config.checklist[key] = !this.state.config.checklist[key];
        }
    }

    openCustomerDisplay() {
        const url = this.state.config?.values?.customer_display_url;
        if (url) {
            window.open(url, "_blank");
        }
    }

    async saveConfig() {
        if (!this.state.config || this.state.configSaving) {
            return;
        }
        this.state.configSaving = true;
        try {
            const payload = {
                ...this.state.config.values,
                checklist: { ...this.state.config.checklist },
            };
            await this.orm.call("pos.config", "lr_config_save", [
                this.pos.config.id,
                payload,
            ]);
            await this.loadConfig();
            await this.load();
            this.pos.notification.add("Configuración guardada.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        } finally {
            this.state.configSaving = false;
        }
    }

    async exportConfig() {
        try {
            const content = await this.orm.call("pos.config", "lr_config_export", [
                this.pos.config.id,
            ]);
            const blob = new Blob([content], { type: "application/json" });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = `la_recaida_pos_config_${this.pos.config.id}.json`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    importConfig(ev) {
        const file = ev.target.files?.[0];
        if (!file) {
            return;
        }
        const reader = new FileReader();
        reader.onload = async () => {
            try {
                await this.orm.call("pos.config", "lr_config_import", [
                    this.pos.config.id,
                    String(reader.result || ""),
                ]);
                await this.loadConfig();
                await this.load();
                this.pos.notification.add("Configuración importada.", { type: "success" });
            } catch (error) {
                this.pos.notification.add(this._errorMessage(error), { type: "danger" });
            }
        };
        reader.readAsText(file, "utf-8");
    }

    async exportStaff() {
        try {
            const content = await this.orm.call("hr.employee", "lr_employee_export", [
                this.pos.config.id,
            ]);
            const blob = new Blob([content], { type: "application/json" });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = `la_recaida_employees_${this.pos.config.id}.json`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    importStaff(ev) {
        const file = ev.target.files?.[0];
        if (!file) {
            return;
        }
        const reader = new FileReader();
        reader.onload = async () => {
            try {
                const summary = await this.orm.call("hr.employee", "lr_employee_import", [
                    this.pos.config.id,
                    String(reader.result || ""),
                ]);
                this.pos.notification.add(
                    `Personal importado: ${summary.empleados_creados} creados, ${summary.empleados_actualizados} actualizados, ${summary.turnos_importados} turnos; ${summary.turnos_omitidos} omitidos.`,
                    { type: "success" }
                );
            } catch (error) {
                this.pos.notification.add(this._errorMessage(error), { type: "danger" });
            }
        };
        reader.readAsText(file, "utf-8");
    }

    async loadChecks() {
        if (!this.orm) {
            return;
        }
        this.state.checksLoading = true;
        this.state.checksError = "";
        try {
            this.state.checks = await this.orm.call("pos.config", "lr_checks_data", [
                this.pos.config.id,
            ]);
        } catch (error) {
            this.state.checks = null;
            this.state.checksError = this._errorMessage(error);
        } finally {
            this.state.checksLoading = false;
        }
    }

    async combineCheck(check) {
        if (!check?.can_combine) {
            return;
        }
        try {
            await this.orm.call("pos.config", "lr_checks_combine", [
                this.pos.config.id,
                check.id,
                check.root_id,
            ]);
            await this.loadChecks();
            await this.load();
            this.pos.notification.add("Cuentas combinadas.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async undoCheck(check) {
        const rootId = check?.root_id || check?.id;
        try {
            await this.orm.call("pos.config", "lr_checks_undo", [
                this.pos.config.id,
                rootId,
            ]);
            await this.loadChecks();
            await this.load();
            this.pos.notification.add("Split deshecho.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async loadReservations() {
        if (!this.orm) {
            return;
        }
        this.state.reservationsLoading = true;
        this.state.reservationsError = "";
        try {
            this.state.reservations = await this.orm.call(
                "pos.config",
                "lr_reservations_data",
                [this.pos.config.id]
            );
        } catch (error) {
            this.state.reservations = null;
            this.state.reservationsError = this._errorMessage(error);
        } finally {
            this.state.reservationsLoading = false;
        }
    }

    reservationForTable(tableId) {
        return (this.state.reservations?.tables || []).find((table) => table.id === tableId) || null;
    }

    openReservation(table) {
        this.state.reservationDraft = {
            ...this.blankReservation(),
            tableId: table.id,
            tableNumber: table.number,
        };
        this.state.reservationOpen = true;
    }

    closeReservation() {
        this.state.reservationOpen = false;
        this.state.reservationDraft = this.blankReservation();
    }

    setReservationField(field, value) {
        this.state.reservationDraft[field] = value;
    }

    async saveReservation() {
        const draft = this.state.reservationDraft;
        if (!draft.tableId) {
            return;
        }
        if (!(draft.partnerName || "").trim()) {
            this.pos.notification.add("El nombre de la reserva es obligatorio.", { type: "danger" });
            return;
        }
        this.state.reservationSaving = true;
        try {
            await this.orm.call("pos.config", "lr_reservation_create", [
                this.pos.config.id,
                draft.tableId,
                {
                    partner_name: draft.partnerName,
                    party_size: draft.partySize,
                    start_at: draft.startAt,
                    duration: draft.duration,
                    phone: draft.phone,
                    note: draft.note,
                },
            ]);
            await this.loadReservations();
            this.closeReservation();
            this.pos.notification.add("Mesa reservada.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        } finally {
            this.state.reservationSaving = false;
        }
    }

    async cancelReservation(reservation) {
        try {
            await this.orm.call("pos.config", "lr_reservation_cancel", [
                this.pos.config.id,
                reservation.id,
            ]);
            await this.loadReservations();
            this.pos.notification.add("Reserva cancelada.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async noShowReservation(reservation) {
        try {
            await this.orm.call("pos.config", "lr_reservation_no_show", [
                this.pos.config.id,
                reservation.id,
            ]);
            await this.loadReservations();
            this.pos.notification.add("Reserva marcada como no-show.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async loadReports() {
        if (!this.orm) {
            return;
        }
        this.state.reportsLoading = true;
        this.state.reportsError = "";
        try {
            this.state.reports = await this.orm.call("pos.config", "lr_reports_data", [
                this.pos.config.id,
                this.state.reportsPeriod,
            ]);
        } catch (error) {
            this.state.reports = null;
            this.state.reportsError = this._errorMessage(error);
        } finally {
            this.state.reportsLoading = false;
        }
    }

    async setReportsPeriod(period) {
        if (this.state.reportsPeriod === period) {
            return;
        }
        this.state.reportsPeriod = period;
        await this.loadReports();
    }

    downloadBlob(content, filename, type) {
        const blob = new Blob([content], { type });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    }

    async exportReportsCsv() {
        try {
            const content = await this.orm.call("pos.config", "lr_reports_csv", [
                this.pos.config.id,
                this.state.reportsPeriod,
            ]);
            this.downloadBlob(
                content,
                `reporte_${this.state.reportsPeriod}_${this.pos.config.id}.csv`,
                "text/csv;charset=utf-8"
            );
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async exportReportsPdf() {
        try {
            const encoded = await this.orm.call("pos.config", "lr_reports_pdf", [
                this.pos.config.id,
                this.state.reportsPeriod,
            ]);
            const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
            this.downloadBlob(
                bytes,
                `reporte_${this.state.reportsPeriod}_${this.pos.config.id}.pdf`,
                "application/pdf"
            );
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    escapeHtml(value) {
        const node = document.createElement("div");
        node.textContent = String(value ?? "");
        return node.innerHTML;
    }

    async printZ(session) {
        try {
            const data = await this.orm.call("pos.config", "lr_session_z", [
                this.pos.config.id,
                session.id,
            ]);
            const symbol = data.currency || "$";
            const money = (value) => `${symbol}${Number(value || 0).toFixed(2)}`;
            const payments = (data.payments || [])
                .map(
                    (row) =>
                        `<tr><td>${this.escapeHtml(row.name)}</td><td class="r">${money(row.amount)}</td></tr>`
                )
                .join("");
            const employees = (data.session.employees || [])
                .map((name) => `<li>${this.escapeHtml(name)}</li>`)
                .join("");
            const html = `<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
                <title>Corte Z</title>
                <style>
                    @page { size: 80mm auto; margin: 3mm; }
                    * { box-sizing: border-box; }
                    body { width: 74mm; margin: 0; font-family: monospace; font-size: 12px; color: #000; }
                    h1 { font-size: 16px; text-align: center; margin: 0 0 2mm; }
                    h2 { font-size: 12px; margin: 3mm 0 1mm; border-top: 1px dashed #000; padding-top: 2mm; }
                    .meta { display: flex; justify-content: space-between; }
                    table { width: 100%; border-collapse: collapse; }
                    td { padding: 1mm 0; }
                    td.r { text-align: right; }
                    ul { margin: 1mm 0; padding-left: 5mm; }
                    .muted { color: #444; font-size: 10px; text-align: center; }
                </style></head><body>
                <h1>LA RECAÍDA BAR</h1>
                <div class="meta"><span>${this.escapeHtml(data.session.name)}</span><span>${this.escapeHtml(data.session.state)}</span></div>
                <div class="meta"><span>Inicio</span><span>${this.escapeHtml(data.session.start_at || "—")}</span></div>
                <div class="meta"><span>Cierre</span><span>${this.escapeHtml(data.session.stop_at || "—")}</span></div>
                <h2>Totales</h2>
                <table>
                    <tr><td>Órdenes</td><td class="r">${data.totals.orders}</td></tr>
                    <tr><td>Venta sin propina</td><td class="r">${money(data.totals.sales)}</td></tr>
                    <tr><td>Impuestos</td><td class="r">${money(data.totals.taxes)}</td></tr>
                    <tr><td>Apertura</td><td class="r">${money(data.session.opening_balance)}</td></tr>
                    <tr><td>Cierre</td><td class="r">${money(data.session.closing_balance)}</td></tr>
                    <tr><td>Diferencia</td><td class="r">${money(data.session.difference)}</td></tr>
                    <tr><td>Depósito</td><td class="r">${data.session.deposit_registered ? money(data.session.deposit_amount) : "Sin registrar"}</td></tr>
                </table>
                <h2>Formas de pago</h2>
                <table>${payments || "<tr><td>Sin pagos</td><td></td></tr>"}</table>
                <h2>Personal</h2>
                <ul>${employees || "<li>—</li>"}</ul>
                <p class="muted">La Recaída Bar · ${this.escapeHtml(data.config)}</p>
                </body></html>`;
            const win = window.open("", "_blank", "width=380,height=680");
            if (!win) {
                this.pos.notification.add("Permite las ventanas emergentes para imprimir.", {
                    type: "danger",
                });
                return;
            }
            win.document.write(html);
            win.document.close();
            win.focus();
            setTimeout(() => win.print(), 300);
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    setTab(tab) {
        if (this.state.tab === tab) {
            return;
        }
        this.state.tab = tab;
        this.pos.navigate("LrAdminScreen", { tab });
        if (tab === "salon") {
            this.loadReservations();
            this.loadChecks();
        }
        if (tab === "reportes") {
            this.loadReports();
        }
        if (["ajustes", "impresion"].includes(tab)) {
            this.loadConfig();
        }
        if (tab === "sistema") {
            this.loadSystem();
        }
    }

    back() {
        this.pos.navigate("FloorScreen");
    }

    openCarta() {
        this.pos.navigate("LrCatalogScreen");
    }

    openStaff() {
        this.pos.navigate("LrEmployeeScreen");
    }

    openInventory() {
        this.pos.navigate("LrInventoryScreen");
    }

    openKds(station) {
        window.open(`/kds?station=${station}`, "_blank");
    }

    openPrinterNew() {
        this.state.printerDraft = this.blankPrinter();
        this.state.printerOpen = true;
    }

    openPrinterEdit(printer) {
        this.state.printerDraft = {
            id: printer.id,
            name: printer.name || "",
            station: printer.station || "bar",
            conn_type: printer.conn_type || "network",
            ip: printer.ip || "",
            port: printer.port || 9100,
            usb_path: printer.usb_path || "",
            auto_print: Boolean(printer.auto_print),
            active: Boolean(printer.active),
        };
        this.state.printerOpen = true;
    }

    closePrinter() {
        this.state.printerOpen = false;
        this.state.printerDraft = this.blankPrinter();
    }

    setPrinterField(field, value) {
        this.state.printerDraft[field] = value;
    }

    async savePrinter() {
        const draft = this.state.printerDraft;
        if (!(draft.name || "").trim()) {
            this.pos.notification.add("El nombre de la impresora es obligatorio.", {
                type: "danger",
            });
            return;
        }
        try {
            await this.orm.call("pos.config", "lr_admin_printer_save", [
                draft.id || false,
                {
                    name: draft.name,
                    station: draft.station,
                    conn_type: draft.conn_type,
                    ip: draft.ip,
                    port: draft.port,
                    usb_path: draft.usb_path,
                    auto_print: draft.auto_print,
                    active: draft.active,
                },
            ]);
            this.closePrinter();
            await this.load();
            this.pos.notification.add("Impresora guardada.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    deletePrinter(printer) {
        this.pos.dialog.add(ConfirmationDialog, {
            title: "Eliminar impresora",
            body: `Se eliminará "${printer.name}". Las comandas dejarán de imprimirse en ella.`,
            confirmLabel: "Eliminar",
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    await this.orm.call("pos.config", "lr_admin_printer_delete", [
                        printer.id,
                    ]);
                    await this.load();
                    this.pos.notification.add("Impresora eliminada.", {
                        type: "success",
                    });
                } catch (error) {
                    this.pos.notification.add(this._errorMessage(error), {
                        type: "danger",
                    });
                }
            },
        });
    }

    async setCategoryStation(category, ev) {
        const station = ev.target.value;
        this.state.categorySaving = category.id;
        try {
            await this.orm.call("pos.config", "lr_admin_set_station", [
                category.id,
                station,
            ]);
            await this.load();
            this.pos.notification.add("Estación KDS actualizada.", {
                type: "success",
            });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
            await this.load();
        } finally {
            this.state.categorySaving = 0;
        }
    }

    async testPrinter(printerId) {
        try {
            await this.orm.call("pos.config", "lr_admin_printer_test", [printerId]);
            this.pos.notification.add("Prueba enviada a la impresora.", {
                type: "success",
            });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    async testReceiptPrinter(printerId) {
        try {
            await this.orm.call("pos.config", "lr_receipt_printer_test", [
                this.pos.config.id,
                printerId,
            ]);
            this.pos.notification.add("Prueba enviada a la impresora de caja.", {
                type: "success",
            });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    blankReceiptPrinter() {
        return {
            id: null,
            name: "",
            printer_type: "epson_epos",
            printer_ip: "",
            usb_path: "",
            use_lna: true,
            use_cashdrawer: false,
            paper_size: "80",
            timeout: 5000,
        };
    }

    openReceiptEdit(printer) {
        this.state.receiptDraft = {
            id: printer.id,
            name: printer.name || "",
            printer_type: printer.printer_type || "epson_epos",
            printer_ip: printer.printer_ip || "",
            usb_path: printer.usb_path || "",
            use_lna: Boolean(printer.use_lna),
            use_cashdrawer: Boolean(printer.use_cashdrawer),
            paper_size: printer.paper_size || "80",
            timeout: printer.timeout || 5000,
        };
        this.state.receiptOpen = true;
    }

    closeReceipt() {
        this.state.receiptOpen = false;
        this.state.receiptDraft = this.blankReceiptPrinter();
    }

    setReceiptField(field, value) {
        this.state.receiptDraft[field] = value;
    }

    async saveReceiptPrinter() {
        const draft = this.state.receiptDraft;
        if (!(draft.name || "").trim()) {
            this.pos.notification.add("El nombre de la impresora es obligatorio.", {
                type: "danger",
            });
            return;
        }
        try {
            await this.orm.call("pos.config", "lr_receipt_printer_save", [
                this.pos.config.id,
                draft.id || false,
                {
                    name: draft.name,
                    printer_ip: draft.printer_ip,
                    usb_path: draft.usb_path,
                    use_lna: draft.use_lna,
                    use_cashdrawer: draft.use_cashdrawer,
                    paper_size: draft.paper_size,
                    timeout: draft.timeout,
                },
            ]);
            this.closeReceipt();
            await this.load();
            this.pos.notification.add("Impresora de recibos guardada.", { type: "success" });
        } catch (error) {
            this.pos.notification.add(this._errorMessage(error), { type: "danger" });
        }
    }

    formatMoney(value) {
        const symbol = this.state.data?.config?.currency || "$";
        const amount = Number(value || 0);
        return `${symbol}${amount.toFixed(2)}`;
    }

    formatDate(value) {
        if (!value) {
            return "—";
        }
        return String(value).replace("T", " ").slice(0, 16);
    }

    kdsCategoryCount() {
        const categories = this.state.data?.categories || [];
        return categories.filter(
            (category) =>
                category.kds_station === "bar" || category.kds_station === "kitchen"
        ).length;
    }

    stationLabel(value) {
        if (value === "bar") {
            return "Barra";
        }
        if (value === "kitchen") {
            return "Cocina";
        }
        if (value === "none") {
            return "Sin comanda";
        }
        return "—";
    }

    sessionLabel(value) {
        if (value === "opened") {
            return "Abierto";
        }
        if (value === "closed") {
            return "Cerrado";
        }
        return value || "—";
    }

    boolLabel(value) {
        return value ? "Sí" : "No";
    }
}

registry.category("pos_pages").add("LrAdminScreen", {
    name: "LrAdminScreen",
    component: LrAdminScreen,
    route: `/pos/ui/${odoo.pos_config_id}/admin/{string:tab}`,
    params: {},
});
