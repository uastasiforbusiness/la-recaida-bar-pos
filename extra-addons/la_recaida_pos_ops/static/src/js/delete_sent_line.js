/** @odoo-module **/
/* global Sha1 */
/*
 * R12 v2 + R15: borrar una línea enviada a estación exige motivo y, si el
 * cajero no tiene la capacidad, el PIN de un encargado en la misma pantalla.
 *
 * El RPC `lr_delete_sent_line` valida el motivo y resuelve al aprobador por
 * el SHA-1 de su PIN (nunca viaja el PIN en claro). Si el servidor rechaza,
 * la línea permanece: no se borra nada de forma optimista.
 */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { TextInputPopup } from "@point_of_sale/app/components/popups/text_input_popup/text_input_popup";
import { NumberPopup } from "@point_of_sale/app/components/popups/number_popup/number_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

function lrSentLines(line) {
    const lines = line.getAllLinesInCombo ? line.getAllLinesInCombo() : [line];
    return lines.filter((candidate) => candidate.kds_sent_at);
}

patch(OrderSummary.prototype, {
    async _setValue(val) {
        if (val !== "remove" || this.pos.numpadMode !== "quantity") {
            return super._setValue(val);
        }
        const selected = this.currentOrder.getSelectedOrderline();
        if (!selected) {
            return super._setValue(val);
        }
        const line = selected.combo_parent_id || selected;
        const sent = lrSentLines(line);
        if (!sent.length) {
            return super._setValue(val);
        }
        const notification = this.env.services.notification;

        const reason = await makeAwaitable(this.dialog, TextInputPopup, {
            title: _t("Motivo del borrado"),
            placeholder: _t("Ej. producto equivocado"),
        });
        if (!reason || !reason.trim()) {
            notification.add(_t("El motivo es obligatorio para borrar una línea enviada."), {
                type: "warning",
            });
            return;
        }

        const cashier = this.pos.accessRight?.loggedCashier;
        let pinHash = false;
        if (cashier && !cashier.lr_can_delete_sent_line) {
            const pin = await makeAwaitable(this.dialog, NumberPopup, {
                title: _t("PIN del encargado"),
                formatDisplayedValue: (value) => value.replace(/./g, "•"),
            });
            if (!pin) {
                return;
            }
            pinHash = Sha1.hash(pin);
        }

        const ids = (line.getAllLinesInCombo ? line.getAllLinesInCombo() : [line])
            .filter((candidate) => Number.isInteger(candidate.id))
            .map((candidate) => candidate.id);
        try {
            await this.pos.data.call(
                "pos.order.line",
                "lr_delete_sent_line",
                [ids, reason.trim(), pinHash],
                { context: { current_cashier_id: cashier?.id || null } }
            );
        } catch (error) {
            notification.add(error.message || _t("No se pudo borrar la línea."), {
                type: "danger",
            });
            return;
        }
        this.currentOrder.removeOrderline(line);
    },
});
