import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as TicketScreen from "@point_of_sale/../tests/pos/tours/utils/ticket_screen_util";
import { negateStep } from "@point_of_sale/../tests/generic_helpers/utils";
import { registry } from "@web/core/registry";

function clickRail(module) {
    return {
        content: `Open rail module ${module}`,
        trigger: `.lr-nav-item[data-lr-module="${module}"]`,
        run: "click",
    };
}

registry.category("web_tour.tours").add("LrBrandingNavigationTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            // El rail "Impresion" debe abrir Herramientas de impresion,
            // no Personal (regresion del switch del sidebar).
            clickRail("impresion"),
            {
                content: "tools screen for impresion is shown",
                trigger: ".lr-tools-screen",
            },
            clickRail("carta"),
            {
                content: "catalog screen is shown",
                trigger: ".lr-catalog-screen",
            },
            {
                content: "select the product to archive",
                trigger: '.lr-catalog-card-name:contains("Lr Nav Beer")',
                run: "click",
            },
            {
                content: "click archive",
                trigger: ".lr-editor-actions .lr-btn-danger",
                run: "click",
            },
            Dialog.confirm("Archivar"),
            clickRail("comandas"),
            ...TicketScreen.isShown(),
            Chrome.createFloatingOrder(),
            ...ProductScreen.isShown(),
            // Par positivo: el producto control sigue en la carta.
            ...ProductScreen.productIsDisplayed("Lr Nav Control"),
            // Regresion: el archivado no debe seguir visible en el POS
            // (la memoria en frontend debe sincronizarse al archivar).
            negateStep(ProductScreen.productIsDisplayed("Lr Nav Beer")[0]),
            Chrome.endTour(),
        ].flat(),
});
