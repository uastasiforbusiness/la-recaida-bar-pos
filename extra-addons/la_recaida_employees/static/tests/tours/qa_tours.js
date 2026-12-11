/** @odoo-module **/
/*
 * Tours de QA visual (opt-in, tag `lr_qa_tour`).
 *
 * Se abren desde el POS con `?debug=1&tour=LrQaLoginTour` (o el nombre que
 * corresponda) sobre una base con los fixtures de
 * `tests/test_qa_tours.py`: empleado "Cajero QA" con PIN 1234 y el producto
 * "Lr QA Beer".
 */
import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as PosHr from "@pos_hr/../tests/tours/utils/pos_hr_helpers";
import { negateStep } from "@point_of_sale/../tests/generic_helpers/utils";
import { registry } from "@web/core/registry";

function openRegisterAs(name, pin) {
    return [
        Chrome.clickBtn("Open Register"),
        ...PosHr.loginScreenIsShown(),
        ...PosHr.login(name, pin),
        Dialog.confirm("Open Register"),
        ...ProductScreen.isShown(),
    ];
}

function deleteSelectedLine() {
    return [
        {
            content: "Select the order line",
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

registry.category("web_tour.tours").add("LrQaLoginTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            ...openRegisterAs("Cajero QA", "1234"),
            Chrome.endTour(),
        ].flat(),
});

registry.category("web_tour.tours").add("LrQaCashMoveTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            ...openRegisterAs("Cajero QA", "1234"),
            ...Chrome.doCashMove("50", "Prueba QA caja"),
            Chrome.endTour(),
        ].flat(),
});

registry.category("web_tour.tours").add("LrQaDeleteLineR12Tour", {
    steps: () =>
        [
            Chrome.startPoS(),
            ...openRegisterAs("Cajero QA", "1234"),
            ...ProductScreen.addOrderline("Lr QA Beer", "1"),
            ...deleteSelectedLine(),
            // R12: antes de KDS el cajero sí puede corregir su línea.
            negateStep({
                content: "Line is gone after the cashier deletes it",
                trigger: ".orderline:contains('Lr QA Beer')",
            }),
            Chrome.endTour(),
        ].flat(),
});
