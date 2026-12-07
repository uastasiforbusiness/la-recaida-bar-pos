/** @odoo-module **/
/*
 * La Recaída - linaje de cuentas divididas.
 * El SplitBillScreen nativo crea cuentas abiertas; aquí se marcan como hijas
 * para poder combinarlas o deshacer el split sin adivinar por nombre.
 */
import { patch } from "@web/core/utils/patch";
import { SplitBillScreen } from "@pos_restaurant/app/screens/split_bill_screen/split_bill_screen";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";

patch(SplitBillScreen.prototype, {
    async _createNewSplitOrder(originalOrder, newOrderName, curOrderUuid) {
        const newOrder = await super._createNewSplitOrder(originalOrder, newOrderName, curOrderUuid);
        newOrder.lr_split_parent_id = originalOrder;
        newOrder.lr_split_root_id = originalOrder.lr_split_root_id || originalOrder;
        newOrder.lr_check_label = newOrderName;
        newOrder.lr_is_split_child = true;
        newOrder.customer_count = 0;
        // Sync the child without a table first: Odoo merges same-table drafts.
        newOrder.table_id = false;
        return newOrder;
    },

    async createSplittedOrder() {
        const original = this.currentOrder;
        const originalCount = original.getCustomerCount();
        await super.createSplittedOrder();
        const newOrder = this.pos.getOrder();
        if (newOrder) {
            newOrder.table_id = original.table_id;
            newOrder.lr_split_parent_id = original;
            newOrder.lr_split_root_id = original.lr_split_root_id || original;
            newOrder.lr_check_label = newOrder.floating_order_name || original.floating_order_name || newOrder.lr_check_label;
            newOrder.lr_is_split_child = true;
            newOrder.setCustomerCount(0);
        }
        if (original && original.table_id) {
            original.setCustomerCount(originalCount);
        }
        if (newOrder) {
            await this.pos.syncAllOrders({ orders: [newOrder] });
        }
        // The native split keeps stale local lines in some terminals. Clear
        // local POS data and reload from the server before any payment.
        await this.pos.reloadData(false);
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
