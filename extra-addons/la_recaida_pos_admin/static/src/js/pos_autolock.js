/** @odoo-module **/
/*
 * La Recaída Bar — auto-bloqueo del POS a la pantalla de PIN.
 *
 * A los 90 segundos sin actividad vuelve a pedir PIN. No interrumpe un cobro
 * en curso y conserva los pasos originales de Odoo como respaldo.
 */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";

patch(PosStore.prototype, {
    get idleTimeout() {
        const coreSteps = super.idleTimeout;
        const lockToPin = {
            timeout: 90000,
            action: () => {
                if (!this.config.module_pos_hr) {
                    return false;
                }
                if (this.router.currentScreen() === "LoginScreen") {
                    return false;
                }
                if (!this.accessRight.loggedCashier) {
                    return false;
                }
                if (this.router.currentScreen() === "PaymentScreen") {
                    return false;
                }
                if (!this.saveIfOrder()) {
                    return false;
                }
                this.showLoginScreen();
                return true;
            },
        };
        const fallback = coreSteps
            .filter((step) => step.timeout !== 120000)
            .map((step) => ({
                ...step,
                action: () => {
                    if (this.router.currentScreen() === "LoginScreen") {
                        return false;
                    }
                    return step.action();
                },
            }));
        return [lockToPin, ...fallback];
    },
});
