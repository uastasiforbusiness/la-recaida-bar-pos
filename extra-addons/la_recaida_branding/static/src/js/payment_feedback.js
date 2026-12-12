/** @odoo-module **/
/*
 * La Recaída Bar — pantalla de cobro y confirmación del pago.
 *
 * Dos reglas de caja que el POS nativo no cubre:
 *  1. El cambio se lee siempre en positivo: Odoo 20 entrega
 *     `remainingDueAmount` con el signo del saldo, y al cajero le aparecía
 *     «Cambio $-60.00» después de recibir $200 por una cuenta de $140.
 *  2. Al validar, la confirmación solo muestra el total. El cajero necesita
 *     ver cuánto efectivo recibió y cuánto cambió devolver, sin abrir el
 *     ticket.
 */

import { patch } from "@web/core/utils/patch";
import { PaymentScreenStatus } from "@point_of_sale/app/screens/payment_screen/payment_status/payment_status";
import { FeedbackScreen } from "@point_of_sale/app/screens/feedback_screen/feedback_screen";

patch(PaymentScreenStatus.prototype, {
    lrAmountText() {
        return this.pos.formatCurrency(
            Math.abs(this.order.remainingDueAmount),
            this.order.orderCurrency.id
        );
    },
});

patch(FeedbackScreen.prototype, {
    /**
     * Pagos realmente recibidos (el cambio es un pago negativo y no cuenta).
     * Devuelve filas listas para pintar: { id, label, amount }.
     */
    lrReceivedLines() {
        const order = this.currentOrder;
        if (!order) {
            return [];
        }
        return order.payment_ids
            .filter((line) => !line.is_change && line.amount > 0)
            .map((line) => ({
                id: line.id ?? line.uuid,
                label:
                    line.payment_method_id?.type === "cash"
                        ? "Efectivo recibido"
                        : line.payment_method_id?.name || "Pago",
                amount: this.pos.formatCurrency(line.amount, line.currency.id),
            }));
    },

    lrChangeText() {
        const order = this.currentOrder;
        if (!order) {
            return "";
        }
        const change = Math.abs(order.change);
        return change ? this.pos.formatCurrency(change, order.currency.id) : "";
    },
});
