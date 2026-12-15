import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as FloorScreen from "@pos_restaurant/../tests/tours/utils/floor_screen_util";
import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("LrOperationalOptionsTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            {
                content: "large scrollbars are enabled",
                trigger: "body.big-scrollbars",
            },
            FloorScreen.clickTable("1"),
            {
                content: "salon product is displayed",
                trigger: '.lr-salon-menu-products .lr-salon-cart-product-name:contains("Lr Options Product")',
            },
            {
                content: "add product from the salon menu",
                trigger: '.lr-salon-cart-product:contains("Lr Options Product")',
                run: "click",
            },
            {
                content: "product is added to the table cart",
                trigger: '.lr-salon-cart-line:contains("Lr Options Product")',
            },
            {
                content: "bill button is displayed",
                trigger: ".lr-salon-cart-bill",
            },
            {
                content: "open manager console",
                trigger: '.lr-nav-item[data-lr-module="configuracion"]',
                run: "click",
            },
            {
                content: "manager console is shown",
                trigger: ".lr-admin-screen",
            },
            {
                content: "open impresion tab",
                trigger: ".lr-admin-tab:contains('Impresión')",
                run: "click",
            },
            {
                content: "bill printing control is enabled",
                trigger: ".lr-admin-check:contains('Botón de impresión de pre-cuenta') input:checked",
            },
            {
                content: "invoice download control is enabled",
                trigger: ".lr-admin-check:contains('Descargar factura PDF al facturar') input:checked",
            },
            {
                content: "product images control is enabled",
                trigger: ".lr-admin-check:contains('Mostrar imágenes de productos') input:checked",
            },
            {
                content: "large scrollbars control is enabled",
                trigger: ".lr-admin-check:contains('Usar barras de desplazamiento grandes') input:checked",
            },
            Chrome.endTour(),
        ].flat(),
});
