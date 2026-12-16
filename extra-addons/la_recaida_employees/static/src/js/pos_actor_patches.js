/** @odoo-module **/
/*
 * La Recaída Bar — actor del cajero en RPC del core.
 *
 * B2: el popup de caja no viaja con `current_cashier_id`; sin él el servidor
 * no puede atribuir la entrada/salida al empleado logueado.
 * B6: `PosStore.deleteOrders` llama `cancel_order_from_pos` con contexto que
 * solo trae `device_identifier`; la cancelación tampoco puede atribuirse.
 *
 * En ambos casos el actor es el cajero logueado por PIN (`loggedCashier`,
 * de pos_hr). El servidor sigue siendo la frontera: valida sesión, compañía
 * y capacidad contra `logged_employee_ids`.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { CashMovePopup } from "@point_of_sale/app/components/popups/cash_move_popup/cash_move_popup";
import { lrAskApproval } from "./pos_approval";

function lrCashierId(pos) {
    const cashier = pos.accessRight?.loggedCashier;
    return cashier?.id || null;
}

patch(CashMovePopup.prototype, {
    _getCashInOutExtraParams() {
        const params = super._getCashInOutExtraParams();
        const cashierId = lrCashierId(this.pos);
        if (!cashierId) {
            return params;
        }
        return {
            ...params,
            context: {
                ...params.context,
                current_cashier_id: cashierId,
            },
        };
    },
});

patch(PosStore.prototype, {
    async deleteOrders(orders, serverIds = [], ignoreChange = false) {
        const cashierId = lrCashierId(this);
        if (!cashierId) {
            return super.deleteOrders(orders, serverIds, ignoreChange);
        }
        const cashier = this.accessRight?.loggedCashier;
        if (cashier && !cashier.lr_can_delete_order && orders?.length) {
            const approval = await lrAskApproval(this, this.env.services.dialog);
            if (!approval) {
                return false;
            }
            this.lrApproval = approval;
        }
        // El núcleo arma el contexto dentro de deleteOrders; se intercepta
        // solo la llamada de cancelación para inyectar al actor y se
        // restaura el servicio al terminar.
        const data = this.data;
        const hadOwnCall = Object.hasOwn(data, "call");
        const originalCall = data.call;
        data.call = (model, method, args = [], kwargs = {}, queue = false) => {
            if (model === "pos.order" && method === "cancel_order_from_pos") {
                kwargs = {
                    ...kwargs,
                    context: {
                        ...kwargs.context,
                        current_cashier_id: cashierId,
                        ...(this.lrApproval
                              ? {
                                  lr_approver_pin: this.lrApproval.pin,
                                  lr_approval_reason: this.lrApproval.reason,
                              }
                            : {}),
                    },
                };
            }
            return originalCall.call(data, model, method, args, kwargs, queue);
        };
        try {
            return await super.deleteOrders(orders, serverIds, ignoreChange);
        } finally {
            if (hadOwnCall) {
                data.call = originalCall;
            } else {
                delete data.call;
            }
            this.lrApproval = null;
        }
    },

    get showCashMoveButton() {
        if (!this.config.cash_control) {
            return false;
        }
        if (this.config.module_pos_hr) {
            // La capacidad del cajero logueado manda sobre el flag estático
            // del usuario de Odoo (que no tiene grupo de manager).
            const cashierId = lrCashierId(this);
            const employee =
                cashierId && this.models["hr.employee"]?.get(cashierId);
            if (employee && employee.lr_has_open_attendance === false) {
                return false;
            }
            if (employee && typeof employee.lr_can_cash_in_out === "boolean") {
                return employee.lr_can_cash_in_out;
            }
        }
        return super.showCashMoveButton;
    },
});
