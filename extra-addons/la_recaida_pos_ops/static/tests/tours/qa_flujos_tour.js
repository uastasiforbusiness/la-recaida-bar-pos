/** @odoo-module **/
/* global posmodel */
/*
 * Tours de QA de los flujos P0 (opt-in, tag `lr_qa_tour`).
 *
 * Cubren la pantalla real de tres flujos que el QA de producción dejó sin
 * verificar. No corren en la suite normal porque necesitan navegador; se
 * ejecutan con:
 *
 *   odoo -d <base> --test-tags /la_recaida_pos_ops:TestQaComandaDeltaTour,/la_recaida_pos_ops:TestQaRefundTour,/la_recaida_pos_ops:TestQaCashCloseTour
 *
 * También se pueden abrir a mano con `?debug=1&tour=<nombre>` sobre una base
 * con los fixtures de `tests/test_qa_tours.py`.
 */
import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as FeedbackScreen from "@point_of_sale/../tests/pos/tours/utils/feedback_screen_util";
import * as FloorScreen from "@pos_restaurant/../tests/tours/utils/floor_screen_util";
import * as Numpad from "@point_of_sale/../tests/generic_helpers/numpad_util";
import * as NumberPopup from "@point_of_sale/../tests/generic_helpers/number_popup_util";
import * as PaymentScreen from "@point_of_sale/../tests/pos/tours/utils/payment_screen_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as TicketScreen from "@point_of_sale/../tests/pos/tours/utils/ticket_screen_util";
import { negateStep } from "@point_of_sale/../tests/generic_helpers/utils";
import { registry } from "@web/core/registry";

/**
 * En mostrador la carta está bloqueada hasta elegir el tipo de pedido. Se
 * elige "Para llevar": el módulo Salón pide el nombre de la cuenta, que es el
 * destino que desbloquea la carta (con cliente ya elegido tomaría su nombre).
 */
function chooseCounterType(orderName) {
    return [
        {
            content: "choose the order type",
            trigger: ".lr-type-gate-option:contains('Para llevar')",
            run: "click",
        },
        {
            content: "type the order name",
            trigger: ".modal textarea",
            run: `edit ${orderName}`,
        },
        {
            content: "confirm the order name",
            trigger: ".modal .btn-primary:not([disabled])",
            run: "click",
        },
        negateStep({
            content: "the type gate is closed",
            trigger: ".lr-type-gate",
        }),
    ];
}

/**
 * El POS solo manda a cocina/barra lo nuevo o modificado (I14). La primera
 * comanda crea la línea; subir la cantidad reabre el botón "Send" y el
 * backend debe marcar la línea como `modified`, no como una línea nueva.
 */
const COMANDA_LINE =
    ".lr-salon-cart-line:has(.lr-salon-cart-name:contains('Lr QA Flow Product'))";
const COMANDA_ADD_ONE = `${COMANDA_LINE} .lr-salon-cart-step[aria-label='Añadir uno']`;

registry.category("web_tour.tours").add("LrQaComandaDeltaTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            FloorScreen.clickTable("1"),
            {
                content: "add the product from the table menu",
                trigger:
                    ".lr-salon-cart-product:has(.lr-salon-cart-product-name:contains('Lr QA Flow Product'))",
                run: "click",
            },
            {
                content: "increase the line to 2 units",
                trigger: COMANDA_ADD_ONE,
                run: "click",
            },
            {
                content: "the cart shows 2 units",
                trigger: `${COMANDA_LINE}:has(.lr-salon-cart-qty:contains('2'))`,
            },
            {
                content: "send the first comanda",
                trigger: ".lr-salon-cart-send:contains('Enviar comanda')",
                run: "click",
            },
            {
                content: "sending returns to the floor plan",
                trigger: ".floor-screen:not(:has(.lr-salon-cart))",
            },
            FloorScreen.clickTable("1"),
            {
                content: "the sent line keeps its 2 units",
                trigger: `${COMANDA_LINE}:has(.lr-salon-cart-qty:contains('2'))`,
            },
            {
                content: "increase the sent line to 3 units",
                trigger: COMANDA_ADD_ONE,
                run: "click",
            },
            {
                content: "only 1 unit is pending",
                trigger:
                    ".lr-salon-cart-send:contains('Enviar comanda') .lr-salon-cart-count:contains('1')",
            },
            {
                content: "send only the delta",
                trigger: ".lr-salon-cart-send:contains('Enviar comanda')",
                run: "click",
            },
            {
                content: "sending the delta returns to the floor plan",
                trigger: ".floor-screen:not(:has(.lr-salon-cart))",
            },
            {
                content: "the backend marks the line as modified and sent",
                trigger: ".floor-screen",
                async run() {
                    const order = posmodel.models["pos.order"].find(
                        (candidate) =>
                            !candidate.finalized &&
                            candidate.lines.some(
                                (item) =>
                                    item.product_id?.display_name ===
                                    "Lr QA Flow Product"
                            )
                    );
                    if (!order) {
                        throw new Error("No se encontró la cuenta enviada.");
                    }
                    await posmodel.syncAllOrders({ orders: [order], force: true });
                    const line = order.lines.find(
                        (candidate) =>
                            candidate.product_id?.display_name ===
                            "Lr QA Flow Product"
                    );
                    if (!line || !Number.isInteger(line.id)) {
                        throw new Error("La línea no se sincronizó con el backend.");
                    }
                    const [data] = await posmodel.data.call(
                        "pos.order.line",
                        "read",
                        [[line.id], ["qty", "kds_sent_at", "lr_kds_event"]]
                    );
                    if (Number(data.qty) !== 3) {
                        throw new Error(`Se esperaban 3 unidades, hay ${data.qty}.`);
                    }
                    if (!data.kds_sent_at) {
                        throw new Error("La comanda no quedó marcada como enviada.");
                    }
                    if (data.lr_kds_event !== "modified") {
                        throw new Error(
                            `Evento KDS inesperado: ${data.lr_kds_event}`
                        );
                    }
                },
            },
            Chrome.endTour(),
        ].flat(),
});

/**
 * Reembolso total desde la pantalla de órdenes: cobra, devuelve la unidad y
 * deja la nota "10.00 Refunded" en la orden original. La inmutabilidad de la
 * venta la garantiza el backend; aquí se cubre el camino del cajero.
 */
registry.category("web_tour.tours").add("LrQaRefundTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            ...chooseCounterType("QA Cliente"),
            ...ProductScreen.addOrderline("Lr QA Flow Product", "1", undefined, "10.00"),
            {
                content: "open the payment screen",
                trigger: ".lr-orderhead-pay",
                run: "click",
            },
            PaymentScreen.clickPaymentMethod("Bank"),
            PaymentScreen.clickValidate(),
            FeedbackScreen.isShown(),
            FeedbackScreen.clickNextOrder(),
            {
                content: "open the paid orders",
                trigger: '.lr-nav-item[data-lr-module="cuentas"]',
                run: "click",
            },
            TicketScreen.selectFilter("Paid"),
            TicketScreen.selectOrderByPrice("10.00"),
            {
                content: "the order line is ready to refund",
                trigger:
                    ".ticket-screen .orderline.selected:contains('Lr QA Flow Product')",
            },
            Numpad.click("1"),
            TicketScreen.toRefundTextContains("1"),
            ...TicketScreen.confirmRefund(),
            {
                content: "the refund needs manager approval",
                trigger: ".modal textarea",
                run: "edit Cliente frecuente",
            },
            {
                content: "send the approval reason",
                trigger: ".modal .btn-primary:contains('Apply')",
                run: "click",
            },
            {
                content: "the manager PIN is requested",
                trigger: '.modal .modal-title:contains("PIN del encargado")',
            },
            ...NumberPopup.enterValue("9876", false),
            {
                content: "the PIN was typed",
                trigger: '.modal .input-value:contains("••••")',
            },
            Dialog.confirm(),
            PaymentScreen.isShown(),
            PaymentScreen.clickPaymentMethod("Bank"),
            PaymentScreen.clickValidate(),
            FeedbackScreen.isShown(),
            FeedbackScreen.clickNextOrder(),
            {
                content: "the refund is paid and nets the sale to zero",
                trigger: ".pos-content",
                async run() {
                    const rows = await posmodel.data.call(
                        "pos.order",
                        "search_read",
                        [
                            [
                                ["session_id", "=", posmodel.session.id],
                                ["state", "=", "paid"],
                                ["amount_total", "<", 0],
                            ],
                            ["amount_total"],
                        ]
                    );
                    if (!rows.some((row) => Math.abs(row.amount_total + 10) < 0.005)) {
                        throw new Error(
                            `No se encontró el reembolso de -10.00: ${JSON.stringify(rows)}`
                        );
                    }
                },
            },
            Chrome.endTour(),
        ].flat(),
});

/**
 * Cierre con arqueo: abre caja con $0, vende $10 en efectivo y declara $8 en
 * el cajón. El POS debe mostrar un faltante de $2 y exigir confirmación antes
 * de cerrar; el faltante se registra, no se "cuadra".
 */
registry.category("web_tour.tours").add("LrQaCashCloseTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            ProductScreen.enterOpeningAmount("0"),
            ...chooseCounterType("QA Cliente"),
            ...ProductScreen.addOrderline("Lr QA Flow Product", "1", undefined, "10.00"),
            {
                content: "open the payment screen",
                trigger: ".lr-orderhead-pay",
                run: "click",
            },
            PaymentScreen.clickPaymentMethod("Cash"),
            PaymentScreen.remainingIs("0.0"),
            PaymentScreen.clickValidate(),
            FeedbackScreen.clickNextOrder(),
            Chrome.clickMenuOption("Close Register"),
            Chrome.closeRegisterPopupIsShown(),
            ProductScreen.closeWithCashAmount("8.00"),
            ProductScreen.cashDifferenceIs("-2.00"),
            Dialog.confirm("Close Register"),
            {
                content: "confirm the difference instead of hiding it",
                trigger: ".modal .btn-primary:contains(Proceed Anyway)",
                run: "click",
                expectUnloadPage: true,
            },
            {
                content: "back to the backend after closing the session",
                trigger: "button:contains(backend)",
                run: "click",
                expectUnloadPage: true,
            },
            {
                trigger: "body",
                expectUnloadPage: true,
            },
        ].flat(),
});
