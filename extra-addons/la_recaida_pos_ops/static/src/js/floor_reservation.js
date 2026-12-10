/** @odoo-module **/
/*
 * La Recaída — mesa reservada y múltiples cuentas.
 * Reutiliza FloorPlan nativo y solo cambia la información del tile.
 */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { PosStore } from "@point_of_sale/app/services/pos_store";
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
        // Desde Salón la cuenta se abre en el carrito lateral, nunca en
        // Punto de venta; fuera del salón sí rige la navegación nativa.
        if (this.pos.router?.currentScreen?.() !== "FloorScreen") {
            this.pos.navigateToOrderScreen(order);
        }
    },

    // Enlazar mesas arrastrando en el plano también queda fuera de alcance.
    // Desvincular una unión previa sí se permite para poder deshacerla.
    mergeOrder(table, parentTable, parentSide, element) {
        if (!parentTable) {
            return super.mergeOrder(table, parentTable, parentSide, element);
        }
        this.pos.notification.add(_t("Unir o transferir mesas no está disponible."), {
            type: "warning",
        });
        return false;
    },

    lrTableStatus(table) {
        // El estado operativo manda sobre ocupación y reserva: una mesa
        // ocupada puede tener la cuenta pedida, y una bloqueada no se usa.
        const state = table?.lr_floor_state;
        if (state === "blocked") {
            return "Bloqueada";
        }
        if (state === "cleaning") {
            return "Por limpiar";
        }
        if (state === "check_requested") {
            return "Cuenta pedida";
        }
        const orders = this.lrTableOrders(table);
        if (orders.length) {
            return "Ocupada";
        }
        if (table?.lr_reservation_state === "reserved") {
            return "Reservada";
        }
        return "Disponible";
    },

    lrTableDot(table) {
        const dots = {
            "Cuenta pedida": "lr-dot-check",
            "Por limpiar": "lr-dot-cleaning",
            Bloqueada: "lr-dot-blocked",
            Reservada: "lr-dot-reserved",
            Disponible: "lr-dot-free",
        };
        return dots[this.lrTableStatus(table)] || "lr-dot-busy";
    },

    async lrSetTableState(table, state, ev) {
        ev?.stopPropagation();
        const orm = this.pos.data?.orm;
        if (!orm || this.lrStateBusy) {
            return;
        }
        this.lrStateBusy = true;
        try {
            await orm.call("pos.config", "lr_table_set_state", [
                this.pos.config.id,
                table.id,
                state,
            ]);
            table.lr_floor_state = state || false;
            table.lr_floor_state_since = state ? new Date().toISOString() : false;
        } catch (error) {
            this.pos.notification.add(
                error?.data?.message || _t("No se pudo cambiar el estado de la mesa."),
                { type: "danger" }
            );
        } finally {
            this.lrStateBusy = false;
        }
    },

    lrTableTotal(table) {
        const orders = this.lrTableOrders(table);
        if (!orders.length) {
            if (table?.lr_floor_state) {
                return "—";
            }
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
            if (table?.lr_floor_state_note) {
                return table.lr_floor_state_note;
            }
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

// Una mesa bloqueada no se abre ni recibe cuentas: el encargado debe
// liberarla primero.
patch(PosStore.prototype, {
    async setTableFromUi(table, orderUuid = null) {
        if (table?.lr_floor_state === "blocked") {
            this.notification.add(
                _t("La mesa está bloqueada. Libérala para abrirla."),
                { type: "warning" }
            );
            return;
        }
        return super.setTableFromUi(table, orderUuid);
    },

    // Unir y transferir mesas quedan fuera de alcance: la mesa se libera
    // cobrando sus cuentas, no moviéndolas a otra mesa (ver docs/pos-invariantes.md I7).
    // Se bloquean también los accesos nativos (arrastre, botones y popup).
    startTransferOrder() {
        this.notification.add(_t("Unir o transferir mesas no está disponible."), {
            type: "warning",
        });
    },

    async transferOrder() {
        this.notification.add(_t("Unir o transferir mesas no está disponible."), {
            type: "warning",
        });
    },

    async mergeTableOrders() {
        this.notification.add(_t("Unir o transferir mesas no está disponible."), {
            type: "warning",
        });
    },
});
