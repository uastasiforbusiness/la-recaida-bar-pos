/** @odoo-module **/
/*
 * La Recaída Bar — parches del POS nativo para acercarlo al diseño de Stitch:
 *  - rail lateral de módulos (Chrome + Navbar)
 *  - cabecera de orden en el panel derecho (ProductScreen)
 *  - mesas en cuadrícula de 3 columnas (FloorPlan en modo kanban)
 */

import { patch } from "@web/core/utils/patch";
import { Chrome } from "@point_of_sale/app/pos_app";
import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { FloorPlanStore } from "@pos_restaurant/app/services/floor_plan/floor_plan_service";
import { FloorScreen } from "@pos_restaurant/app/screens/floor_screen/floor_screen";
import {
    LrSidebar,
    LrTopbarTitle,
    LrOrderHeader,
    LrSalonCart,
} from "./pos_sidebar";

// La vista del salón la decide el ajuste "lr_floor_view" del centro de control.
// Se aplica en init(), antes de que el store lea localStorage, para que el
// valor guardado por el encargado gane sobre la preferencia local de la tablet.
patch(FloorPlanStore.prototype, {
    init(pos) {
        super.init(pos);
        const view = pos?.config?.lr_floor_view;
        if (view === "kanban" || view === "grid") {
            this.storedFloorPlanStyle = view;
        }
        document.body.classList.toggle("lr-theme-light", pos?.config?.lr_theme === "light");
    },
});

patch(Chrome, {
    components: { ...Chrome.components, LrSidebar },
});

patch(Navbar, {
    components: { ...Navbar.components, LrTopbarTitle },
});

patch(ProductScreen, {
    components: { ...ProductScreen.components, LrOrderHeader },
});

patch(TicketScreen, {
    components: { ...TicketScreen.components, LrOrderHeader },
});

patch(FloorScreen, {
    components: { ...FloorScreen.components, LrSalonCart },
});

// El estado de mesa (lrTableStatus/lrTableTotal/lrTableMeta) lo define
// la_recaida_pos_ops (floor_reservation.js); aquí solo se pinta.
