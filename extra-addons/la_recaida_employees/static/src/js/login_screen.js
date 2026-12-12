/** @odoo-module **/
import { LoginScreen } from "@point_of_sale/app/screens/login_screen/login_screen";
import { patch } from "@web/core/utils/patch";

patch(LoginScreen.prototype, {
    getLoginEmployees() {
        if (!this.pos.config.module_pos_hr) {
            return [];
        }
        return this.pos.accessRight.getPosEmployees().slice(0, 8);
    },
    async selectLoginEmployee(employee) {
        if (!this.pos.config.module_pos_hr) {
            return;
        }
        if (
            await this.pos.setCashierFromBadge(employee, {
                needsPin: () => true,
                allowSameCashier: true,
            })
        ) {
            this.pos.accessRight.hasLoggedIn.set(true);
            this.cashierLogIn();
        }
    },
});
