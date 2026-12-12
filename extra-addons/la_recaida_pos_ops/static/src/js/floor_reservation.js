/** @odoo-module **/
/*
 * La Recaída — mesa reservada y múltiples cuentas.
 * Reutiliza FloorPlan nativo y solo cambia la información del tile.
 */
import { onWillDestroy, proxy } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { FloorPlan } from "@pos_restaurant/app/screens/floor_screen/floor_plan/floor_plan";
import { lrNotifyError } from "@la_recaida_branding/js/notify";

// La posición de una mesa vive en el transform CSS del elemento arrastrado.
const LR_TRANSLATE_RE = /translate\(\s*(-?[\d.]+)px\s*,\s*(-?[\d.]+)px\s*\)/;

// Fecha/hora en el formato crudo del servidor (UTC, "YYYY-MM-DD HH:MM:SS").
// Los campos Datetime del modelo del POS no aceptan ISO con T/Z.
function lrRawNow() {
    const now = new Date();
    const pad = (value) => String(value).padStart(2, "0");
    return (
        `${now.getUTCFullYear()}-${pad(now.getUTCMonth() + 1)}-${pad(now.getUTCDate())}` +
        ` ${pad(now.getUTCHours())}:${pad(now.getUTCMinutes())}:${pad(now.getUTCSeconds())}`
    );
}

function lrReadTranslate(element) {
    const match = LR_TRANSLATE_RE.exec(element?.style?.transform || "");
    if (!match) {
        return null;
    }
    return { left: Number(match[1]), top: Number(match[2]) };
}

const LR_CHECK_STATE_LABELS = {
    draft: "Borrador",
    paid: "Pagada",
    done: "Registrada",
    cancel: "Cancelada",
};

patch(FloorPlan.prototype, {
    setup() {
        super.setup();
        // Reloj compartido de la pantalla: la etiqueta de tiempo se recalcula
        // sin depender de que llegue una orden nueva.
        this.lrClock = proxy({ now: Date.now() });
        this.lrClockTimer = setInterval(() => {
            this.lrClock.now = Date.now();
        }, 30000);
        onWillDestroy(() => clearInterval(this.lrClockTimer));
    },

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

    // Arrastrar una mesa la reubica en el plano: es la única edición de plano
    // abierta a todos los puestos, sin el editor completo. Soltar sobre otra
    // mesa conserva la unión nativa; soltar en vacío guarda la posición.
    mergeOrder(table, parentTable, parentSide, element) {
        if (parentTable) {
            return super.mergeOrder(table, parentTable, parentSide, element);
        }
        this.lrSaveTablePosition(table, element);
        return true;
    },

    async lrSaveTablePosition(table, element) {
        const position = lrReadTranslate(element);
        if (!position || !table?.uuid) {
            return;
        }
        this.floorPlanStore.updateElement(table.uuid, position);
        try {
            await this.floorPlanStore.save();
        } catch {
            this.pos.notification.add(
                _t("No se pudo guardar la posición de la mesa."),
                { type: "danger" }
            );
        }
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
        if (state === "abandoned") {
            return "Se fue sin pagar";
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

    lrTableOpenedAt(table) {
        // Manda la cuenta mas antigua abierta en la mesa; sin cuentas, el
        // estado de sala (por ejemplo "por limpiar") tambien corre su reloj.
        const stamps = this.lrTableOrders(table)
            // Las cuentas anteriores al campo no traen lr_opened_at: la fecha
            // de la orden evita que la mesa parezca recien abierta.
            .map((order) => order.lr_opened_at || order.date_order)
            .filter(Boolean)
            .map((value) => new Date(value).getTime())
            .filter((value) => Number.isFinite(value));
        if (stamps.length) {
            return Math.min(...stamps);
        }
        const since = table?.lr_floor_state_since
            ? new Date(table.lr_floor_state_since).getTime()
            : NaN;
        return Number.isFinite(since) ? since : null;
    },

    lrTableElapsedMin(table) {
        const opened = this.lrTableOpenedAt(table);
        if (opened === null) {
            return 0;
        }
        const now = this.lrClock?.now ?? Date.now();
        return Math.max(0, Math.floor((now - opened) / 60000));
    },

    lrTableDelayed(table) {
        if (!this.lrTableOrders(table).length) {
            return false;
        }
        const limit = Number(table?.lr_attention_min || 45);
        return limit > 0 && this.lrTableElapsedMin(table) > limit;
    },

    lrTableDot(table) {
        // El semaforo: demorada gana sobre ocupada, cuenta pedida y reserva.
        if (this.lrTableDelayed(table)) {
            return "lr-dot-delayed";
        }
        const dots = {
            "Cuenta pedida": "lr-dot-check",
            "Por limpiar": "lr-dot-cleaning",
            Bloqueada: "lr-dot-blocked",
            "Se fue sin pagar": "lr-dot-abandoned",
            Reservada: "lr-dot-reserved",
            Disponible: "lr-dot-free",
        };
        return dots[this.lrTableStatus(table)] || "lr-dot-busy";
    },

    lrMarkAbandoned(table, ev) {
        ev?.stopPropagation();
        this.pos.dialog.add(ConfirmationDialog, {
            title: "Se fue sin pagar",
            body:
                `Se cancelarán las cuentas abiertas de la mesa ${table.table_number}. ` +
                "Nada se borra: la mesa queda marcada en azul hasta que la liberes.",
            confirmLabel: "Marcar abandonada",
            // Sin `cancel` la plantilla no pinta el botón Cancelar; con
            // `backdrop: true` (apagado por defecto en POS) también se
            // cierra al clicar fuera del diálogo.
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    await this.pos.data.orm.call(
                        "pos.config",
                        "lr_table_mark_abandoned",
                        [this.pos.config.id, table.id, "Se fue sin pagar"]
                    );
                    // Las cuentas locales quedaron canceladas en el servidor:
                    // se recarga para no resucitarlas al sincronizar.
                    await this.pos.data.resetIndexedDB();
                    window.location.reload();
                } catch (error) {
                    lrNotifyError(this.pos, error, {
                        title: _t("No se marcó la mesa como abandonada"),
                        hint: _t("Vuelve a intentar; la mesa sigue en su estado anterior."),
                    });
                }
            },
        });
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
            // Campo Datetime del modelo del POS: se guarda en formato servidor
            // ("YYYY-MM-DD HH:MM:SS"); un ISO con T/Z rompe la reactividad.
            table.lr_floor_state_since = state ? lrRawNow() : false;
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se cambió el estado de la mesa"),
                hint: _t("Actualiza el plano y vuelve a intentar."),
            });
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

});
