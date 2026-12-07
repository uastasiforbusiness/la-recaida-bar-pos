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
        newOrder.lr_split_parent_id = originalOrder;
        newOrder.lr_split_root_id = originalOrder.lr_split_root_id || originalOrder;
        newOrder.lr_check_label = newOrderName;
        newOrder.lr_is_split_child = true;
        return newOrder;
    },
});
