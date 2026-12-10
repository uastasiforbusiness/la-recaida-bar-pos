/** @odoo-module **/
/*
 * La Recaída — abrir una mesa pide comensales antes de entrar al carrito.
 *
 * Odoo 20 navega al carrito en cuanto se toca la mesa. Aquí se intercepta
 * solo la apertura de una mesa vacía: se pregunta el número de comensales y
 * el carrito se abre únicamente al confirmar. Cancelar deja al usuario en
 * Salón y Mesas.
 */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { NumberPopup } from "@point_of_sale/app/components/popups/number_popup/number_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

patch(PosStore.prototype, {
    async setTableFromUi(table, orderUuid = null) {
        const target = table?.parent_id ? table.getParent() : table;
        const openOrder = target?.getOrders
            ? target
                  .getOrders()
                  .find((order) =>
                      orderUuid ? order.uuid === orderUuid : !order.finalized
                  )
            : null;
        if (!target || openOrder || this.isOrderTransferMode) {
            return super.setTableFromUi(table, orderUuid);
        }
        const count = await makeAwaitable(this.dialog, NumberPopup, {
            title: `Comensales · Mesa ${target.table_number ?? ""}`.trim(),
            startingValue: target.lr_reservation_party_size || target.seats || 1,
        });
        if (count === undefined || count === null || count === "") {
            return;
        }
        const result = await super.setTableFromUi(table, orderUuid);
        const order = this.getOrder();
        if (order && order.table_id?.id === target.id && !order.finalized) {
            order.setCustomerCount(parseInt(count, 10) || 1);
            order.uiState.guestSetted = true;
            this.addPendingOrder([order.id]);
        }
        return result;
    },
});

/*
 * Salón nunca navega al cajero. Al abrir una mesa DESDE el plano, se
 * permanece en Salón con el carrito de la mesa visible (LrSalonCart en
 * la_recaida_branding): ahí se toma la comanda sin tocar dinero, tenga el rol
 * que tenga quien abre la mesa. El flujo nativo siempre navega a
 * ProductScreen tras setTable; aquí se revierte a FloorScreen cuando el
 * origen fue el salón. Abrir mesa desde TicketScreen sí conserva el
 * destino nativo (Punto de venta).
 */
patch(PosStore.prototype, {
    async setTableFromUi(table, orderUuid = null) {
        const fromSalon = this.router?.currentScreen?.() === "FloorScreen";
        const result = await super.setTableFromUi(table, orderUuid);
        if (fromSalon) {
            // Volver al plano con la orden de la mesa seleccionada: la
            // comanda se toma en Salón, el cajero cobra en su puesto.
            this.navigate("FloorScreen", {});
        }
        return result;
    },
});
