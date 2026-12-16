/** @odoo-module **/
/*
 * La Recaída — tipo de pedido de la cuenta.
 * Vive en el carrito de Salón porque es una propiedad de la orden, no de la
 * mesa: una mesa puede tener una cuenta para llevar.
 */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { LrSalonCart } from "@la_recaida_pos_admin/js/pos_sidebar";
import { lrNotifyError } from "@la_recaida_branding/js/notify";

const LR_ORDER_TYPES = [
    { key: "dine_in", label: "Mesa" },
    { key: "takeout", label: "Para llevar" },
    { key: "delivery", label: "Domicilio" },
];

patch(PosOrder.prototype, {
    setup(vals) {
        super.setup(vals);
        // La serialización manda false por los campos sin valor; para que el
        // default del servidor (required=True) nunca reciba NULL, la orden
        // nace con su tipo explícito.
        if (!this.lr_order_type) {
            this.lr_order_type = "dine_in";
        }
    },
});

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
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo guardar el tipo de pedido"),
                hint: _t("Revisa la conexión y vuelve a elegir el tipo."),
            });
        }
    },
});
