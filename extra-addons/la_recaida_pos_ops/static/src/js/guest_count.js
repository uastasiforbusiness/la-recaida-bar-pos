/** @odoo-module **/
/*
 * La Recaída — el carrito de Salón:
 * - la mesa abre directo, sin el teclado de comensales (se ajustan después
 *   tocando la píldora «4p» de la cabecera del carrito);
 * - al abrir una mesa desde el plano se permanece en Salón.
 */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";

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
