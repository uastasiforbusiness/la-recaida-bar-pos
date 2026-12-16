/** @odoo-module **/
/*
 * La Recaída Bar — inicio de turno obligatorio.
 *
 * Tras el PIN, si el empleado logueado no tiene asistencia abierta, el POS
 * solo permite la página LrShiftStartScreen. El servidor sigue siendo la
 * barrera real: sin asistencia abierta se rechazan órdenes, pagos y caja.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import {
    SHIFT_SCREEN,
    lrGateTarget,
    lrShiftRequired,
} from "./shift_gate_logic";

patch(PosStore.prototype, {
    get defaultPage() {
        if (lrShiftRequired(this)) {
            return { page: SHIFT_SCREEN, params: {} };
        }
        return super.defaultPage;
    },

    async selectCashier(...args) {
        const employee = await super.selectCashier(...args);
        if (lrShiftRequired(this) && this.router?.currentScreen() !== SHIFT_SCREEN) {
            this.navigate(SHIFT_SCREEN, {});
        }
        return employee;
    },

    navigate(page, params = {}) {
        const target = lrGateTarget(this, page);
        if (target !== page) {
            return super.navigate(target, {});
        }
        return super.navigate(page, params);
    },
});
