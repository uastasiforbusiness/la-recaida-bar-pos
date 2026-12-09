/** @odoo-module **/
/*
 * La Recaída — server-first: solo `lr_split_apply` crea cuentas hijas.
 * El split nativo se bloquea; la única entrada es LrSplitScreen.
 */
import { patch } from "@web/core/utils/patch";
import { SplitBillScreen } from "@pos_restaurant/app/screens/split_bill_screen/split_bill_screen";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";

patch(SplitBillScreen.prototype, {
    async _createNewSplitOrder() {
        this.pos.notification.add("Divide con la pantalla de La Recaída.", {
            type: "warning",
        });
        return null;
    },

    async createSplittedOrder() {
        this.pos.notification.add("Divide con la pantalla de La Recaída.", {
            type: "warning",
        });
    },

    async paySplittedOrder() {
        this.pos.notification.add("Divide con la pantalla de La Recaída.", {
            type: "warning",
        });
    },
});

patch(ControlButtons.prototype, {
    async openSplitPage() {
        if (!this.pos.config.lr_split_enabled) {
            this.pos.notification.add("Split check en mantenimiento.", { type: "warning" });
            return;
        }
        try {
            await this.pos.syncAllOrders({
                orders: [this.currentOrder],
                force: true,
                throw: true,
            });
            this.pos.navigate("LrSplitScreen", { orderUuid: this.currentOrder.uuid });
        } catch {
            this.pos.notification.add("No se pudo guardar la cuenta para dividir.", {
                type: "danger",
            });
        }
    },
});
