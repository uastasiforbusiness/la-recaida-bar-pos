/** @odoo-module **/
/*
 * La Recaída Bar — R16 arqueo ciego.
 *
 * El servidor omite el efectivo esperado cuando el cajero no tiene
 * `lr_blind_cash_close`; aquí solo se completa el cuadro:
 *  - `getClosePosInfo` manda el actor (el servidor decide si oculta),
 *  - el conteo no se prellena con el esperado,
 *  - la diferencia no se muestra hasta que el cajero teclea su conteo.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";

patch(PosStore.prototype, {
    async getClosePosInfo() {
        const cashier = this.accessRight?.loggedCashier;
        if (!cashier?.id) {
            return super.getClosePosInfo();
        }
        return this.data.call(
            "pos.session",
            "get_closing_control_data",
            [[this.session.id]],
            { context: { current_cashier_id: cashier.id } }
        );
    },
});

patch(ClosePosPopup.prototype, {
    isBlindCashClose() {
        return Boolean(this.props.default_cash_details?.blind);
    },
    cashCountEntered() {
        const cash = this.props.default_cash_details;
        const counted = cash && this.state.payments[cash.id]?.counted;
        return counted !== undefined && counted !== null && counted !== "";
    },
    showDifference() {
        return !this.isBlindCashClose() || this.cashCountEntered();
    },
    getInitialState() {
        const state = super.getInitialState();
        if (this.isBlindCashClose()) {
            const cash = this.props.default_cash_details;
            if (cash && state.payments[cash.id]) {
                state.payments[cash.id].counted = "";
            }
        }
        return state;
    },
});
