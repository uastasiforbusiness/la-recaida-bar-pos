import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import { registry } from "@web/core/registry";

function clickRail(module) {
    return {
        content: `Open rail module ${module}`,
        trigger: `.lr-nav-item[data-lr-module="${module}"]`,
        run: "click",
    };
}

// Humo de la capa unificada: cada pantalla conserva su cabecera y su
// contenedor con data-lr-screen. No prueba lógica de negocio.
registry.category("web_tour.tours").add("LrUnifiedUiSmokeTour", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            clickRail("configuracion"),
            { content: "admin root", trigger: '[data-lr-screen="admin"]' },
            { content: "admin header", trigger: ".lr-admin-screen .lr-admin-head" },
            {
                content: "admin tabs are tabs",
                trigger: '.lr-admin-tabs [role="tab"][aria-selected="true"]',
            },
            clickRail("carta"),
            { content: "catalog root", trigger: '[data-lr-screen="catalog"]' },
            clickRail("inventario"),
            { content: "inventory root", trigger: '[data-lr-screen="inventory"]' },
            { content: "inventory header", trigger: ".lr-inv-screen .lr-inv-head" },
            clickRail("personal"),
            { content: "employees root", trigger: '[data-lr-screen="employees"]' },
            { content: "employees header", trigger: ".lr-emp-screen .lr-emp-head" },
            Chrome.endTour(),
        ].flat(),
});
