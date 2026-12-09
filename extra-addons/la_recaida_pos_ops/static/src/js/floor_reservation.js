/** @odoo-module **/
/*
 * La Recaída — mesa reservada y múltiples cuentas.
 * Reutiliza FloorPlan nativo y solo cambia la información del tile.
 */
import { patch } from "@web/core/utils/patch";
import { FloorPlan } from "@pos_restaurant/app/screens/floor_screen/floor_plan/floor_plan";

const LR_CHECK_STATE_LABELS = {
    draft: "Borrador",
    paid: "Pagada",
    done: "Registrada",
    cancel: "Cancelada",
};

patch(FloorPlan.prototype, {
    lrTableOrders(table) {
        return table && table.getOrders ? table.getOrders() : [];
    },

    lrTableChecks(table) {
        const orders = [...this.lrTableOrders(table)].sort((a, b) =>
            String(a.uuid || a.id).localeCompare(String(b.uuid || b.id))
        );
        return orders
            .map((order, index) => {
                const key = String(order.uuid || order.id);
                return {
                    key,
                    label:
                        order.lr_check_label ||
                        order.floating_order_name ||
                        (order.name && order.name !== "/" ? order.name : "") ||
                        `Cuenta ${index + 1}`,
                    total: order.currencyDisplayPriceIncl || "—",
                    state:
                        LR_CHECK_STATE_LABELS[order.state] ||
                        (order.finalized ? "Finalizada" : "Borrador"),
                    order,
                };
            })
            .sort(
                (a, b) =>
                    a.label.localeCompare(b.label, "es", {
                        numeric: true,
                        sensitivity: "base",
                    }) || a.key.localeCompare(b.key)
            );
    },

    lrOpenCheck(order, ev) {
        ev.stopPropagation();
        if (this.pos.isOrderTransferMode) {
            return;
        }
        this.pos.setOrder(order);
        this.pos.navigateToOrderScreen(order);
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
        const total = this.pos.currency.round(
            orders.reduce((sum, order) => sum + order.priceIncl, 0)
        );
        return `Total · ${this.pos.formatCurrency(total)}`;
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
