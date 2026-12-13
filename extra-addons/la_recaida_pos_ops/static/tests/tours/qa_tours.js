/** @odoo-module **/
/* global posmodel */
/*
 * Tours de QA visual (opt-in, tag `lr_qa_tour`).
 *
 * Se abren desde el POS con `?debug=1&tour=LrQaDeleteSentLineTour` sobre una
 * base con los fixtures de `tests/test_qa_tours.py`: "Cajero QA" (PIN 1234,
 * sin permiso para borrar líneas enviadas), "Encargado QA" (PIN 9876) y el
 * producto "Lr QA Beer".
 */
import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as PosHr from "@pos_hr/../tests/tours/utils/pos_hr_helpers";
import { negateStep } from "@point_of_sale/../tests/generic_helpers/utils";
import { registry } from "@web/core/registry";

function openRegisterAs(name, pin) {
    // El PIN se muestra directo al montar el login (sin tarjeta previa).
    return [
        ...PosHr.loginScreenIsShown(),
        ...PosHr.login(name, pin),
        Dialog.confirm("Open Register"),
        ...ProductScreen.isShown(),
    ];
}

/**
 * Sincroniza la cuenta y marca la línea como enviada a KDS antes de borrarla.
 *
 * El guard del POS decide por `kds_sent_at` local; el RPC del servidor exige
 * que la línea esté realmente enviada para pedir el PIN. Se hace por ORM (no
 * se inventa el estado solo en el cliente) para que el tour cubra el flujo
 * real de motivo + aprobación.
 */
function markSelectedLineAsSent() {
    return {
        content: "Sync the order and mark the line as sent to the KDS",
        trigger: ".orderline:contains('Lr QA Beer')",
        async run() {
            const order = posmodel.getOrder();
            await posmodel.syncAllOrders({ orders: [order], force: true });
            const line = posmodel
                .getOrder()
                .lines.find(
                    (candidate) =>
                        candidate.product_id?.display_name === "Lr QA Beer"
                );
            if (!line || !Number.isInteger(line.id)) {
                throw new Error("La línea no se sincronizó con el backend.");
            }
            const sentAt = new Date().toISOString();
            await posmodel.data.call(
                "pos.order.line",
                "write",
                [[line.id], { kds_sent_at: sentAt }]
            );
            line.kds_sent_at = sentAt;
        },
    };
}

function deleteSelectedLine() {
    return [
        {
            content: "Select the sent order line",
            trigger: ".orderline:contains('Lr QA Beer')",
            run: "click",
        },
        {
            content: "Delete the selected line (numpad backspace)",
            trigger: 'button.numpad-button[value="Backspace"]',
            run: "click",
        },
    ];
}

function enterManagerPin() {
    return ["9", "8", "7", "6"].map((digit) => ({
        content: `Type the manager PIN digit ${digit}`,
        trigger: `.modal:not(.o_inactive_modal) .numpad-button[value="${digit}"]`,
        run: "click",
    }));
}

registry.category("web_tour.tours").add("LrQaDeleteSentLineTour", {
    steps: () =>
        [
            Chrome.clickBtn("Open Register"),
            ...openRegisterAs("Cajero QA", "1234"),
            ...ProductScreen.addOrderline("Lr QA Beer", "1"),
            ...ProductScreen.clickLine("Lr QA Beer"),
            markSelectedLineAsSent(),
            ...deleteSelectedLine(),
            {
                content: "The reason dialog is mandatory",
                trigger: ".modal:not(.o_inactive_modal) textarea",
                run: "edit Producto equivocado QA",
            },
            Dialog.confirm("Apply"),
            {
                content: "The cashier cannot delete a sent line without a manager",
                trigger:
                    '.modal:not(.o_inactive_modal) .numpad-button[value="9"]',
            },
            ...enterManagerPin(),
            Dialog.confirm(),
            negateStep({
                content: "The sent line is gone after the manager approval",
                trigger: ".orderline:contains('Lr QA Beer')",
            }),
            Chrome.endTour(),
        ].flat(),
});
