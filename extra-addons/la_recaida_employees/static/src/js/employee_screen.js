/** @odoo-module **/
/*
 * La Recaída Bar — Personal dentro del POS.
 *
 * Usa la API ya existente de `hr.employee`:
 *  - lr_pos_employee_directory
 *  - lr_pos_employee_save
 *  - lr_pos_employee_archive
 *
 * Lectura: grupo viewer (lo tienen todos los usuarios POS).
 * Escritura: grupo manager (encargados) y validación en servidor.
 */

import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import {
    errorMessage,
    initial as initialOf,
    toInt as toIntValue,
} from "@la_recaida_base/js/utils";

const ROLE_LABELS = {
    manager: "Encargado",
    cashier: "Cajero",
    supervised: "Supervisado",
    restrictive: "Restringido",
    none: "Sin rol",
};

const ROLE_OPTIONS = [
    { value: "none", label: "Sin rol" },
    { value: "cashier", label: "Cajero" },
    { value: "supervised", label: "Supervisado" },
    { value: "restrictive", label: "Restringido" },
    { value: "manager", label: "Encargado" },
];

const ROLE_FILTERS = [
    { value: "all", label: "Todos" },
    { value: "manager", label: "Encargado" },
    { value: "cashier", label: "Cajero" },
    { value: "supervised", label: "Supervisado" },
    { value: "restrictive", label: "Restringido" },
    { value: "none", label: "Sin rol" },
];

export class LrEmployeeScreen extends Component {
    static template = "la_recaida_employees.LrEmployeeScreen";
    static storeOnOrder = false;

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this.roleOptions = ROLE_OPTIONS;
        this.roleFilters = ROLE_FILTERS;
        this.state = proxy({
            data: null,
            loading: true,
            error: "",
            query: "",
            roleFilter: "all",
            attendanceBusyId: null,
            archived: false,
            drawerOpen: false,
            employeeId: null,
            draft: this.blankDraft(),
            saving: false,
            toast: "",
            myTurno: false,
            turnoBusy: false,
        });
        this._toastTimer = null;
        onMounted(() => this.load());
        onWillUnmount(() => clearTimeout(this._toastTimer));
    }

    blankDraft() {
        return {
            name: "",
            phone: "",
            email: "",
            job_id: 0,
            department_id: 0,
            emergency_contact_name: "",
            emergency_contact_phone: "",
            pin: "",
            barcode: "",
            role: "none",
            role_locked: false,
            active: true,
            attendance_state: "checked_out",
            image: false,
            newImage: false,
            capabilities: {},
            role_preset: {},
            week: { ordinary: 0, worked: 0, overtime: 0, double: 0, triple: 0 },
        };
    }

    async load() {
        if (!this.orm) {
            this.state.loading = false;
            this.state.error = "El servicio de datos del POS no está disponible.";
            return;
        }
        this.state.loading = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call(
                "hr.employee",
                "lr_pos_employee_directory",
                [this.pos.config.id, this.state.archived]
            );
            this.state.myTurno = await this.orm.call(
                "lr.turno.asignado",
                "lr_pos_turno_pending",
                [this.pos.config.id]
            ).catch(() => false);
        } catch (error) {
            this.state.data = null;
            this.state.error = errorMessage(error, "No se pudo cargar el personal.");
        } finally {
            this.state.loading = false;
        }
    }

    async confirmTurno() {
        if (!this.state.myTurno || this.state.turnoBusy) {
            return;
        }
        this.state.turnoBusy = true;
        try {
            await this.orm.call("lr.turno.asignado", "lr_pos_turno_confirm", [
                this.pos.config.id,
                this.state.myTurno.turno_id,
            ]);
            this.state.myTurno = await this.orm.call(
                "lr.turno.asignado",
                "lr_pos_turno_pending",
                [this.pos.config.id]
            );
            this.showToast("Turno confirmado.");
        } catch (error) {
            this.showToast(errorMessage(error, "No se pudo confirmar el turno."));
        } finally {
            this.state.turnoBusy = false;
        }
    }

    showToast(message) {
        this.state.toast = message;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this.state.toast = "";
        }, 3000);
    }

    visibleEmployees() {
        const rows = this.state.data?.employees || [];
        const query = (this.state.query || "").trim().toLowerCase();
        const roleFilter = this.state.roleFilter || "all";
        return rows.filter((employee) => {
            if (roleFilter !== "all" && employee.role !== roleFilter) {
                return false;
            }
            if (!query) {
                return true;
            }
            return [
                employee.name,
                employee.job,
                employee.department,
                employee.phone,
                employee.role,
                ROLE_LABELS[employee.role] || "",
            ]
                .join(" ")
                .toLowerCase()
                .includes(query);
        });
    }

    checkedInCount() {
        return (this.state.data?.employees || []).filter(
            (employee) => employee.attendance_state === "checked_in"
        ).length;
    }

    totalSales() {
        return (this.state.data?.employees || []).reduce(
            (total, employee) => total + Number(employee.sales_today || 0),
            0
        );
    }

    totalTips() {
        if (typeof this.state.data?.tips_today_total === "number") {
            return this.state.data.tips_today_total;
        }
        return (this.state.data?.employees || []).reduce(
            (total, employee) => total + Number(employee.tips_today || 0),
            0
        );
    }

    formatMoney(value) {
        const symbol = this.state.data?.currency || "$";
        return `${symbol}${Number(value || 0).toFixed(2)}`;
    }

    formatHours(value) {
        return `${Number(value || 0).toFixed(1)} h`;
    }

    toInt(value) {
        return toIntValue(value);
    }

    initial(name) {
        return initialOf(name);
    }

    imageSrc(image) {
        if (!image) {
            return "";
        }
        return String(image).startsWith("data:")
            ? image
            : `data:image/png;base64,${image}`;
    }

    roleLabel(role) {
        return ROLE_LABELS[role] || "Sin rol";
    }

    attendanceLabel(employee) {
        if (employee.attendance_state === "checked_in") {
            return "En turno";
        }
        return employee.check_in ? "Salió" : "Fuera";
    }

    onQueryInput(ev) {
        this.state.query = ev.target.value || "";
    }

    setArchived(archived) {
        if (this.state.archived === archived) {
            return;
        }
        this.state.archived = archived;
        this.load();
    }

    setRoleFilter(value) {
        this.state.roleFilter = value;
    }

    canAttendance(employee) {
        if (!employee?.id || this.state.archived) {
            return false;
        }
        if (this.state.data?.can_edit) {
            return true;
        }
        return this.pos.accessRight?.loggedCashier?.id === employee.id;
    }

    async attendanceAction(employee) {
        const employeeId = employee?.id;
        if (!employeeId || this.state.attendanceBusyId || !this.canAttendance(employee)) {
            return;
        }
        const action =
            employee.attendance_state === "checked_in" ? "check_out" : "check_in";
        const cashier = this.pos.accessRight?.loggedCashier;
        const isOther = Boolean(this.state.data?.can_edit) && cashier?.id !== employeeId;
        if (isOther) {
            const name =
                (this.state.data?.employees || []).find((row) => row.id === employeeId)?.name ||
                "el empleado";
            this.pos.dialog.add(ConfirmationDialog, {
                title:
                    action === "check_out"
                        ? "Cerrar turno de otro empleado"
                        : "Iniciar turno de otro empleado",
                body:
                    action === "check_out"
                        ? `Se cerrará el turno de ${name}. La acción queda auditada.`
                        : `Se iniciará el turno de ${name}. La acción queda auditada.`,
                confirmLabel: action === "check_out" ? "Cerrar turno" : "Iniciar turno",
                cancelLabel: "Cancelar",
                cancel: () => {},
                backdrop: true,
                confirm: () => this._doAttendance(employeeId, action),
            });
            return;
        }
        await this._doAttendance(employeeId, action);
    }

    async _doAttendance(employeeId, action) {
        if (!employeeId || this.state.attendanceBusyId) {
            return;
        }
        this.state.attendanceBusyId = employeeId;
        try {
            const logged = this.pos.accessRight?.loggedCashier;
            const context = {};
            if (logged?.id) {
                context.current_cashier_id = logged.id;
            }
            this.state.data = await this.orm.call(
                "hr.employee",
                "lr_pos_employee_attendance",
                [this.pos.config.id, employeeId, action, this.state.archived],
                { context }
            );
            const cashier = this.pos.accessRight?.loggedCashier;
            if (cashier && cashier.id === employeeId) {
                cashier.lr_has_open_attendance = action === "check_in";
                if (action === "check_out") {
                    // Cerrar el turno propio desde Personal también sale del POS.
                    this.pos.resetCashier();
                    this.pos.navigate("LoginScreen");
                    return;
                }
            }
            this.showToast(action === "check_in" ? "Entrada registrada." : "Salida registrada.");
        } catch (error) {
            this.showToast(errorMessage(error, "No se pudo registrar la asistencia."));
        } finally {
            this.state.attendanceBusyId = null;
        }
    }

    setField(field, value) {
        this.state.draft[field] = value;
    }

    onPinInput(ev) {
        const value = String(ev.target.value || "")
            .replace(/[^0-9]/g, "")
            .slice(0, 4);
        ev.target.value = value;
        this.setField("pin", value);
    }

    capabilityGroups() {
        return [
            { title: "Pagos", keys: ["lr_can_pay", "lr_can_discount", "lr_can_change_price", "lr_can_refund", "lr_can_cash_in_out", "lr_can_close_session", "lr_blind_cash_close"] },
            { title: "Órdenes", keys: ["lr_can_take_orders", "lr_can_delete_unsent_line", "lr_can_delete_sent_line", "lr_can_delete_order"] },
        ];
    }

    capabilityLabel(key) {
        return {
            lr_can_pay: "Cobrar (cerrar pago)",
            lr_can_discount: "Aplicar descuento",
            lr_can_change_price: "Cambiar precio",
            lr_can_refund: "Reembolsar",
            lr_can_cash_in_out: "Entradas/salidas de caja",
            lr_blind_cash_close: "Puede ver el efectivo esperado al cerrar",
            lr_can_close_session: "Cerrar su gaveta de efectivo",
            lr_can_take_orders: "Tomar órdenes",
            lr_can_delete_unsent_line: "Borrar línea antes de enviar",
            lr_can_delete_sent_line: "Borrar línea enviada a KDS",
            lr_can_delete_order: "Cancelar/borrar orden",
        }[key] || key;
    }

    capabilityValue(key) {
        return Boolean(this.state.draft.capabilities?.[key]);
    }

    capabilityDeviates() {
        const preset = this.state.draft.role_preset || {};
        return Object.keys(preset).some(
            (key) => Boolean(this.state.draft.capabilities?.[key]) !== Boolean(preset[key])
        );
    }

    async onRoleChange(emp) {
        const newRole = emp?.target?.value || "none";
        const hadOverrides = this.capabilityDeviates();
        const apply = () => {
            this.state.draft.role = newRole;
            const found = (this.state.data?.employees || []).find((e) => e.role === newRole);
            this.state.draft.role_preset = found?.role_preset || {};
            this.state.draft.capabilities = { ...this.state.draft.role_preset };
        };
        if (hadOverrides && this.pos?.dialog) {
            this.pos.dialog.add(ConfirmationDialog, {
                title: "Cambiar rol",
                body: "Se restablecerán los permisos personalizados al preset del nuevo rol.",
                confirmLabel: "Restablecer",
                cancelLabel: "Cancelar",
                cancel: () => {},
                backdrop: true,
                confirm: apply,
            });
            return;
        }
        apply();
    }

    toggleCapability(key, ev) {
        if (!this.state.draft.capabilities) this.state.draft.capabilities = {};
        this.state.draft.capabilities[key] = Boolean(ev?.target?.checked);
    }

    resetPreset() {
        this.state.draft.capabilities = { ...this.state.draft.role_preset };
    }

    openNew() {
        this.state.employeeId = null;
        this.state.draft = this.blankDraft();
        this.state.drawerOpen = true;
    }

    openEmployee(employee) {
        this.state.employeeId = employee.id;
        this.state.draft = {
            name: employee.name || "",
            phone: employee.phone || "",
            email: employee.email || "",
            job_id: employee.job_id || 0,
            department_id: employee.department_id || 0,
            emergency_contact_name: employee.emergency_contact_name || "",
            emergency_contact_phone: employee.emergency_contact_phone || "",
            pin: "",
            barcode: employee.barcode || "",
            role: employee.role || "none",
            role_locked: Boolean(employee.role_locked),
            active: Boolean(employee.active),
            attendance_state: employee.attendance_state || "checked_out",
            image: employee.image || false,
            newImage: false,
            capabilities: { ...employee.capabilities },
            role_preset: employee.role_preset || {},
            week: {
                ordinary: employee.weekly_ordinary_hours || 0,
                worked: employee.week_worked_hours || 0,
                overtime: employee.week_overtime_hours || 0,
                double: employee.week_double_hours || 0,
                triple: employee.week_triple_hours || 0,
            },
        };
        this.state.drawerOpen = true;
    }

    closeDrawer() {
        if (this.state.saving) {
            return;
        }
        this.state.drawerOpen = false;
    }

    onImage(ev) {
        const file = ev.target.files?.[0];
        if (!file) {
            return;
        }
        if (file.size > 2 * 1024 * 1024) {
            this.showToast("La imagen no puede superar 2 MB.");
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            const result = String(reader.result || "");
            this.state.draft.newImage = result.split(",")[1] || false;
            this.state.draft.image = result || false;
        };
        reader.readAsDataURL(file);
    }

    async save() {
        if (this.state.saving) {
            return;
        }
        const draft = this.state.draft;
        if (!(draft.name || "").trim()) {
            this.showToast("El nombre del empleado es obligatorio.");
            return;
        }
        const vals = {
            name: draft.name.trim(),
            work_phone: draft.phone || "",
            work_email: draft.email || "",
            lr_emergency_contact_name: draft.emergency_contact_name || "",
            lr_emergency_contact_phone: draft.emergency_contact_phone || "",
            job_id: draft.job_id || false,
            department_id: draft.department_id || false,
            barcode: draft.barcode || "",
            role: draft.role || "none",
        };
        if (draft.pin) {
            vals.pin = draft.pin;
        }
        if (draft.newImage) {
            vals.image_1920 = draft.newImage;
        }
        if (this.state.data?.can_edit && draft.capabilities) {
            vals.capabilities = { ...draft.capabilities };
        }
        this.state.saving = true;
        try {
            this.state.data = await this.orm.call(
                "hr.employee",
                "lr_pos_employee_save",
                [this.pos.config.id, this.state.employeeId || false, vals, this.state.archived]
            );
            this.state.drawerOpen = false;
            this.showToast(
                this.state.employeeId ? "Empleado actualizado." : "Empleado creado."
            );
        } catch (error) {
            this.showToast(errorMessage(error, "No se pudo cargar el personal."));
        } finally {
            this.state.saving = false;
        }
    }

    archiveEmployee() {
        const employeeId = this.state.employeeId;
        if (!employeeId) {
            return;
        }
        const archiving = Boolean(this.state.draft.active);
        this.pos.dialog.add(ConfirmationDialog, {
            title: archiving ? "Archivar empleado" : "Reactivar empleado",
            body: archiving
                ? "El empleado dejará de aparecer en el POS. No se borra su historial."
                : "El empleado volverá a aparecer en el POS.",
            confirmLabel: archiving ? "Archivar" : "Reactivar",
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    this.state.data = await this.orm.call(
                        "hr.employee",
                        "lr_pos_employee_archive",
                        [
                            this.pos.config.id,
                            employeeId,
                            archiving,
                            this.state.archived,
                        ]
                    );
                    this.state.drawerOpen = false;
                    this.showToast(
                        archiving ? "Empleado archivado." : "Empleado reactivado."
                    );
                } catch (error) {
                    this.showToast(errorMessage(error, "No se pudo cargar el personal."));
                }
            },
        });
    }

    back() {
        this.pos.navigate("FloorScreen");
    }

    refresh() {
        this.load();
    }
}

registry.category("pos_pages").add("LrEmployeeScreen", {
    name: "LrEmployeeScreen",
    component: LrEmployeeScreen,
    route: `/pos/ui/${odoo.pos_config_id}/employees`,
    params: {},
});
