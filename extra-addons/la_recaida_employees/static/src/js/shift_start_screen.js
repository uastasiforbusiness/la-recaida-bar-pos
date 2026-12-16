/** @odoo-module **/
/*
 * La Recaída Bar — página obligatoria de inicio de turno.
 *
 * El empleado no entra a piso/carta/cobro hasta registrar su asistencia.
 * Si hay turno publicado pendiente, primero lo confirma. Si no hay turno
 * confirmado, el servidor exige autorización de un encargado (PIN + motivo)
 * y registra el evento shift_override.
 */
import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { errorMessage } from "@la_recaida_base/js/utils";
import { lrAskApproval } from "./pos_approval";
import { lrOfflineAllowsPos } from "./shift_gate_logic";

export class LrShiftStartScreen extends Component {
    static template = "la_recaida_employees.LrShiftStartScreen";
    static storeOnOrder = false;

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this.state = proxy({
            loading: true,
            busy: false,
            error: "",
            status: null,
            offline: false,
        });
        onMounted(() => {
            document.body.classList.add("lr-shift-gate");
            this.refresh();
        });
        onWillUnmount(() => document.body.classList.remove("lr-shift-gate"));
    }

    get cashier() {
        return this.pos.accessRight?.loggedCashier || null;
    }

    get pending() {
        return this.state.status?.turno_pending || false;
    }

    initial() {
        return (this.cashier?.name || "E").trim().charAt(0).toUpperCase();
    }

    async refresh() {
        const cashier = this.cashier;
        if (!cashier) {
            this.pos.navigate("LoginScreen", {});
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
            this.state.status = await this.orm.call(
                "hr.employee",
                "lr_pos_status",
                [this.pos.config.id],
                { context: { current_cashier_id: cashier.id } }
            );
            this.state.offline = false;
        } catch {
            this.state.offline = true;
            if (lrOfflineAllowsPos(cashier)) {
                this.goToPos();
                return;
            }
            this.state.status = {
                has_open_attendance: false,
                turno_pending: false,
                can_operate: false,
            };
            this.state.error =
                "Sin conexión: no se puede verificar tu turno. Conéctate para iniciar turno.";
        } finally {
            this.state.loading = false;
        }
        if (this.state.status?.has_open_attendance) {
            // El servidor es la verdad: si otro terminal o Personal ya fichó,
            // el estado local debe alcanzar al backend antes de navegar.
            cashier.lr_has_open_attendance = true;
            this.goToPos();
        }
    }

    async startShift(approval = null) {
        const cashier = this.cashier;
        if (!cashier || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            if (this.pending) {
                await this.orm.call("lr.turno.asignado", "lr_pos_turno_confirm", [
                    this.pos.config.id,
                    this.pending.turno_id,
                ]);
                this.state.status.turno_pending = false;
            }
            const context = { current_cashier_id: cashier.id };
            if (approval) {
                context.lr_approver_pin = approval.pin;
                context.lr_approval_reason = approval.reason;
            }
            const kwargs = { context };
            await this.orm.call(
                "hr.employee",
                "lr_pos_employee_attendance",
                [this.pos.config.id, cashier.id, "check_in", false],
                kwargs
            );
            cashier.lr_has_open_attendance = true;
            // Releer el estado real (rol/capacidad efectivos) para que la UI
            // consuma lo mismo que el backend expone. Si falla la red, el
            // estado local ya permite entrar con la asistencia cacheada.
            await this.refresh();
        } catch (error) {
            const message = errorMessage(error, "No se pudo iniciar el turno.");
            if (!approval && /autorizaci[oó]n|encargado/i.test(message)) {
                const ask = await lrAskApproval(this.pos, this.pos.env.services.dialog);
                if (ask) {
                    this.state.busy = false;
                    return this.startShift(ask);
                }
            }
            this.state.error = message;
        } finally {
            this.state.busy = false;
        }
    }

    goToPos() {
        const next = this.pos.defaultPage;
        this.pos.navigate(next.page, next.params);
    }

    leave() {
        if (this.state.busy) {
            return;
        }
        this.pos.resetCashier();
        this.pos.navigate("LoginScreen", {});
    }
}

registry.category("pos_pages").add("LrShiftStartScreen", {
    name: "LrShiftStartScreen",
    component: LrShiftStartScreen,
    route: `/pos/ui/${odoo.pos_config_id}/shift`,
    params: {},
});
