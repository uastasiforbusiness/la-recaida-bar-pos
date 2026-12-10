/** @odoo-module **/
/*
 * La Recaída — tipo de pedido de la cuenta.
 * Vive en el carrito de Salón porque es una propiedad de la orden, no de la
 * mesa: una mesa puede tener una cuenta para llevar.
 */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LrSalonCart } from "@la_recaida_branding/js/pos_sidebar";

const LR_ORDER_TYPES = [
    { key: "dine_in", label: "Mesa" },
    { key: "takeout", label: "Para llevar" },
    { key: "delivery", label: "Domicilio" },
];

patch(LrSalonCart.prototype, {
    lrOrderTypes() {
        return LR_ORDER_TYPES;
    },

    orderType() {
        return this.order()?.lr_order_type || "dine_in";
    },

    async setOrderType(type) {
        const order = this.order();
        if (!order || order.finalized || this.orderType() === type) {
            return;
        }
        order.lr_order_type = type;
        try {
            if (order.id) {
                await this.pos.syncAllOrders({ orders: [order], force: true });
            } else {
                // Sin id aun: el tipo viaja con el proximo envio de la cuenta.
                order.updateLastChange?.();
            }
        } catch {
            this.pos.notification.add(
                _t("No se pudo guardar el tipo de pedido."),
                { type: "danger" }
            );
        }
    },
});
