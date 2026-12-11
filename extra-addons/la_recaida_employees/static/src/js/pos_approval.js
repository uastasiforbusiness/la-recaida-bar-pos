/** @odoo-module **/
/* global Sha1 */
/*
 * R15 — aprobación por PIN del encargado en la misma pantalla.
 *
 * El cajero no cambia de sesión: escribe el motivo y el encargado teclea su
 * PIN. Solo viaja el SHA-1. El servidor resuelve al aprobador y valida que
 * tenga la capacidad concreta; sin eso, la acción sigue denegada.
 *
 * El contexto de aprobación viaja en el sync de la orden (descuento, precio,
 * reembolso), en la cancelación y en el movimiento de caja. Se limpia al
 * terminar para no autorizar una acción posterior por error.
 */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { CashMovePopup } from "@point_of_sale/app/components/popups/cash_move_popup/cash_move_popup";
import { TextInputPopup } from "@point_of_sale/app/components/popups/text_input_popup/text_input_popup";
import { NumberPopup } from "@point_of_sale/app/components/popups/number_popup/number_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

export async function lrAskApproval(pos, dialog) {
    const reason = await makeAwaitable(dialog, TextInputPopup, {
        title: _t("Motivo de la autorización"),
        placeholder: _t("Ej. cliente frecuente"),
    });
    if (!reason || reason.trim().length < 3) {
        pos.env.services.notification.add(
            _t("Escribe un motivo de al menos 3 caracteres."),
            { type: "warning" }
        );
        return null;
    }
    const pin = await makeAwaitable(dialog, NumberPopup, {
        title: _t("PIN del encargado"),
        formatDisplayedValue: (value) => value.replace(/./g, "•"),
    });
    if (!pin) {
        return null;
    }
    return { reason: reason.trim(), pin_hash: Sha1.hash(pin) };
}

function lrCashier(pos) {
    return pos.accessRight?.loggedCashier || null;
}

function lrDiscountNeedsApproval(cashier, value) {
    if (!cashier || !(value > 0)) {
        return false;
    }
    const limit = cashier.lr_discount_limit_pct || 0;
    return !cashier.lr_can_discount || (limit && value > limit);
}

patch(PosStore.prototype, {
    async setDiscountFromUI(line, val) {
        const cashier = lrCashier(this);
        if (lrDiscountNeedsApproval(cashier, parseFloat(val))) {
            const approval = await lrAskApproval(this, this.env.services.dialog);
            if (!approval) {
                return;
            }
            this.lrApproval = approval;
        }
        return super.setDiscountFromUI(line, val);
    },

    getSyncAllOrdersContext(orders, options = {}) {
        const context = super.getSyncAllOrdersContext(orders, options);
        if (this.lrApproval) {
            context.lr_approver_pin_hash = this.lrApproval.pin_hash;
            context.lr_approval_reason = this.lrApproval.reason;
        }
        return context;
    },

    async syncAllOrders(options) {
        const result = await super.syncAllOrders(options);
        this.lrApproval = null;
        return result;
    },
});

patch(OrderSummary.prototype, {
    async setLinePrice(line, price) {
        const cashier = lrCashier(this.pos);
        if (cashier && !cashier.lr_can_change_price) {
            const approval = await lrAskApproval(this.pos, this.dialog);
            if (!approval) {
                return;
            }
            this.pos.lrApproval = approval;
        }
        return super.setLinePrice(line, price);
    },
});

patch(TicketScreen.prototype, {
    async onDoRefund() {
        const cashier = lrCashier(this.pos);
        if (cashier && !cashier.lr_can_refund) {
            const approval = await lrAskApproval(this.pos, this.dialog);
            if (!approval) {
                return;
            }
            this.pos.lrApproval = approval;
        }
        return super.onDoRefund();
    },
});

patch(CashMovePopup.prototype, {
    async confirm() {
        const cashier = lrCashier(this.pos);
        if (cashier && !cashier.lr_can_cash_in_out) {
            const approval = await lrAskApproval(this.pos, this.dialog);
            if (!approval) {
                return;
            }
            this.lrApproval = approval;
        }
        try {
            return await super.confirm();
        } finally {
            this.lrApproval = null;
        }
    },

    _getCashInOutExtraParams() {
        const params = super._getCashInOutExtraParams() || {};
        if (!this.lrApproval) {
            return params;
        }
        return {
            ...params,
            context: {
                ...params.context,
                lr_approver_pin_hash: this.lrApproval.pin_hash,
                lr_approval_reason: this.lrApproval.reason,
            },
        };
    },
});
