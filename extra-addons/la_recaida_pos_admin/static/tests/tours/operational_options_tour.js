import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as RestaurantProductScreen from "@pos_restaurant/../tests/tours/utils/product_screen_util";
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
            ...ProductScreen.clickDisplayedProduct("Lr Options Product"),
            {
                content: "product image is displayed",
                trigger: '.product-card .product-img img[alt="Lr Options Product"]',
            },
            ...ProductScreen.clickControlButtonMore(),
            {
                content: "bill button is displayed",
                trigger: ProductScreen.controlButtonTrigger("Bill"),
            },
            {
                content: "add a manual course",
                trigger: ProductScreen.controlButtonTrigger("Course"),
                run: "click",
            },
            ...RestaurantProductScreen.fireCourseButtonHighlighted("Course 1"),
            ...RestaurantProductScreen.fireCourseButton(),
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
