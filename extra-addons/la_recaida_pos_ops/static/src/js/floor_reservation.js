/** @odoo-module **/
/*
 * La Recaída — mesa reservada y múltiples cuentas.
 * Reutiliza FloorPlan nativo y solo cambia la información del tile.
 */
import { patch } from "@web/core/utils/patch";
import { FloorPlan } from "@pos_restaurant/app/screens/floor_screen/floor_plan/floor_plan";

patch(FloorPlan.prototype, {
    lrTableOrders(table) {
        return table && table.getOrders ? table.getOrders() : [];
    },

    lrTableStatus(table) {
        const orders = this.lrTableOrders(table);
        if (orders.length) {
            return "Ocupada";
        }
        if (table?.lr_reservation_state === "reserved") {
            return "Reservada";
        }
        return "Disponible";
    },

    lrTableTotal(table) {
        const orders = this.lrTableOrders(table);
        if (!orders.length) {
            return table?.lr_reservation_state === "reserved" ? "—" : "Libre";
        }
        if (orders.length === 1) {
            return orders[0].currencyDisplayPriceIncl || "—";
        }
        const total = orders.reduce((sum, order) => sum + Number(order.totalDue || 0), 0);
        const symbol = this.pos?.currency?.symbol || "$";
        return `${orders.length} cuentas · ${symbol}${total.toFixed(2)}`;
    },

    lrTableMeta(table) {
        const orders = this.lrTableOrders(table);
        const seats = table?.seats;
        if (!orders.length) {
            return table?.lr_reservation_state === "reserved"
                ? table.lr_reservation_label || `Cap. ${seats}p`
                : seats
                  ? `Cap. ${seats}p`
                  : "";
        }
        const covers = orders.reduce((sum, order) => sum + Number(order.customer_count || 0), 0);
        const duration = table.orderDuration ? table.orderDuration() : false;
        return [
            orders.length > 1 ? `${orders.length} cuentas` : null,
            covers ? `${covers}p` : seats ? `${seats}p` : null,
            duration,
        ]
            .filter(Boolean)
            .join(" · ");
    },
});
