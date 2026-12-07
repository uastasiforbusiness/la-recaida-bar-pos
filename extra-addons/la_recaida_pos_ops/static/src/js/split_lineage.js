/** @odoo-module **/
/*
 * La Recaída - linaje de cuentas divididas.
 * El SplitBillScreen nativo crea cuentas abiertas; aquí se marcan como hijas
 * para poder combinarlas o deshacer el split sin adivinar por nombre.
 */
import { patch } from "@web/core/utils/patch";
import { SplitBillScreen } from "@pos_restaurant/app/screens/split_bill_screen/split_bill_screen";

patch(SplitBillScreen.prototype, {
    async _createNewSplitOrder(originalOrder, newOrderName, curOrderUuid) {
        const newOrder = await super._createNewSplitOrder(originalOrder, newOrderName, curOrderUuid);
        newOrder.table_id = originalOrder.table_id;
        newOrder.lr_split_parent_id = originalOrder;
        newOrder.lr_split_root_id = originalOrder.lr_split_root_id || originalOrder;
        newOrder.lr_check_label = newOrderName;
        newOrder.lr_is_split_child = true;
        newOrder.customer_count = 0;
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
        if (newOrder && original) {
            await this.pos.syncAllOrders({ orders: [original, newOrder] });
        }
    },
});
