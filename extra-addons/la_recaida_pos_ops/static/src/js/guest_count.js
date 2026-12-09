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
            startingValue: target.seats || 1,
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
 * Salón no navega al cajero. Al abrir una mesa desde el plano, el mesero
 * debe quedarse en Salón con el carrito de la mesa visible, no caer en
 * ProductScreen (Punto de venta). El flujo nativo siempre navega a
 * ProductScreen tras setTable; aquí se revierte a FloorScreen si el puesto
 * no tiene permiso de cobro.
 */
const LR_PAY_ROLES = ["cashier", "manager", "restrictive"];

patch(PosStore.prototype, {
    async setTableFromUi(table, orderUuid = null) {
        const result = await super.setTableFromUi(table, orderUuid);
        if (
            this.config?.module_pos_hr &&
            !this.accessRight?.hasEmployeeRole(LR_PAY_ROLES)
        ) {
            // Volver al plano con la orden de la mesa seleccionada: el
            // mesero toma la orden desde Salón, no entra al cajero.
            this.navigate("FloorScreen", {});
        }
        return result;
    },
});
