/** @odoo-module **/
/*
 * La Recaída Bar — shell del POS (rail de módulos, título de pantalla y
 * cabecera de la orden). Replica la estructura del design system de Stitch
 * sobre el POS nativo de Odoo, sin sustituir la lógica de venta.
 */

import { Component, proxy } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { LR_TOOL_SOURCES } from "./tools_screen";

const MODULES = [
    { key: "mesas", label: "Salón", icon: "table", title: "Salón" },
    { key: "comandas", label: "Punto de venta", icon: "receipt", title: "Punto de venta" },
    { key: "carta", label: "Carta", icon: "beer", title: "Catálogo y Precios" },
    { key: "impresion", label: "Impresión", icon: "printer", title: "Impresión y Rutas" },
    { key: "caja", label: "Caja", icon: "cash", title: "Caja, Cobros y Cierre" },
    { key: "inventario", label: "Inventario", icon: "box", title: "Control de Stock" },
    { key: "personal", label: "Empleados", icon: "users", title: "Empleados" },
    { key: "configuracion", label: "Configuración", icon: "settings", title: "Centro de control La Recaida" },
];

export class LrSidebar extends Component {
    static template = "la_recaida_branding.LrSidebar";

    setup() {
        this.pos = usePos();
        this.state = proxy({
            module: sessionStorage.getItem("lr_active_module") || "mesas",
            canConfigure: false,
        });
        Promise.all([
            user.hasGroup("base.group_system"),
            user.hasGroup("la_recaida_pos_config.group_lr_config_viewer"),
            user.hasGroup("point_of_sale.group_pos_manager"),
        ])
            .then(([isAdmin, isViewer, isPosManager]) => {
                this.state.canConfigure = isAdmin || isViewer || isPosManager;
            })
            .catch(() => {});
    }

    modules() {
        return MODULES.filter((m) => m.key !== "configuracion" || this.state.canConfigure);
    }

    isLogin() {
        return this.pos.router.currentScreen() === "LoginScreen";
    }

    activeModule() {
        const screen = this.pos.router.currentScreen();
        if (screen === "FloorScreen") {
            return "mesas";
        }
        if (screen === "PaymentScreen") {
            return "caja";
        }
        if (screen === "LrCatalogScreen") {
            return "carta";
        }
        if (screen === "LrAdminScreen") {
            return "configuracion";
        }
        if (screen === "LrEmployeeScreen") {
            return "personal";
        }
        if (screen === "LrInventoryScreen") {
            return "inventario";
        }
        if (screen === "ProductScreen" || screen === "TicketScreen") {
            return "comandas";
        }
        return this.state.module;
    }

    operatorName() {
        return this.pos.accessRight?.cashier?.name || "Operador";
    }

    operatorInitial() {
        return (this.operatorName() || "O").trim().charAt(0).toUpperCase();
    }

    _setModule(module) {
        this.state.module = module;
        sessionStorage.setItem("lr_active_module", module);
    }

    async _openCash() {
        const order = this.pos.getOrder();
        if (order && order.lines && order.lines.length) {
            this.pos.pay();
            return;
        }
        // Sin orden que cobrar, "Caja" es el cuadre/cierre de turno.
        if (this.pos.session.state !== "opened") {
            this.pos.dialog.add(AlertDialog, {
                title: _t("Caja"),
                body: _t("El turno todavía no está abierto."),
            });
            return;
        }
        if (!(await user.hasGroup("point_of_sale.group_pos_manager"))) {
            this.pos.dialog.add(AlertDialog, {
                title: _t("Caja"),
                body: _t("Abre una mesa u orden para cobrar. El cierre de turno es solo para encargados."),
            });
            return;
        }
        await this.pos.closeSession();
    }

    async go(module) {
        if (module === "configuracion") {
            this._setModule(module);
            this.pos.navigate("LrAdminScreen", { tab: "resumen" });
            return;
        }
        this._setModule(module);
        switch (module) {
            case "mesas":
                this.pos.navigate("FloorScreen");
                break;
            case "comandas":
                this.pos.navigate("TicketScreen");
                break;
            case "carta":
                this.pos.navigate("LrCatalogScreen");
                break;
            case "caja":
                await this._openCash();
                break;
            case "impresion":
                this.pos.navigate("LrToolsScreen", { module });
                break;
            case "personal": {
                const hasStaff = this.pos.router?.registeredScreens?.().has("LrEmployeeScreen");
                if (hasStaff) {
                    this.pos.navigate("LrEmployeeScreen");
                } else {
                    this.pos.navigate("LrToolsScreen", { module });
                }
                break;
            }
            case "inventario": {
                const hasInventory = this.pos.router?.registeredScreens?.().has("LrInventoryScreen");
                if (hasInventory) {
                    this.pos.navigate("LrInventoryScreen");
                } else {
                    this.pos.navigate("LrToolsScreen", { module });
                }
                break;
            }
        }
    }

    toggleSidebar() {
        document.body.classList.toggle("lr-sidebar-expanded");
    }

    lock() {
        this.pos.resetCashier();
        this.pos.navigate("LoginScreen");
    }
}

export class LrTopbarTitle extends Component {
    static template = "la_recaida_branding.LrTopbarTitle";

    setup() {
        this.pos = usePos();
    }

    title() {
        const screen = this.pos.router.currentScreen();
        if (screen === "LrToolsScreen") {
            const moduleKey = this.pos.router.currentScreenParams().module;
            return LR_TOOL_SOURCES[moduleKey]?.title || "Módulo";
        }
        const titles = {
            FloorScreen: "Salón · comandero",
            ProductScreen: "Punto de venta · comandas y cobro",
            LrCatalogScreen: "Catálogo y Precios",
            LrAdminScreen: "Consola de encargado",
            LrEmployeeScreen: "Personal",
            LrInventoryScreen: "Inventario",
            PaymentScreen: "Caja",
            TicketScreen: "Punto de venta · órdenes y comandas",
        };
        return titles[screen] || "La Recaída Bar";
    }

    station() {
        // Puesto de la terminal: comandero en Salón, cajero en Punto de venta.
        const role = this.pos.accessRight?.cashier?._role;
        if (!this.pos.config?.module_pos_hr || !role) {
            return false;
        }
        return role === "supervised" ? "Comandero" : "Cajero";
    }

    occupancy() {
        if (this.pos.router.currentScreen() !== "FloorScreen") {
            return false;
        }
        try {
            const tables = this.pos.models["restaurant.table"].filter((t) => !t.parent_id);
            const busy = tables.filter(
                (t) => this.pos.getActiveOrdersOnTable(t).length
            ).length;
            return `${busy} de ${tables.length} ocupadas`;
        } catch {
            return false;
        }
    }
}

export class LrOrderHeader extends Component {
    static template = "la_recaida_branding.LrOrderHeader";

    setup() {
        this.pos = usePos();
        this.state = proxy({ sending: false });
    }
    order() {
        return this.pos.getOrder();
    }

    canSend() {
        return Boolean(this.order() && this.order().lines && this.order().lines.length);
    }

    canSplit() {
        return Boolean(
            this.order() &&
            this.order().lines &&
            this.order().lines.reduce((sum, line) => sum + (line.qty || 0), 0) >= 2 &&
            this.pos.accessRight?.canSplitOrder &&
            this.pos.config?.lr_split_enabled
        );
    }

    async openSplit() {
        if (!this.canSplit()) {
            return;
        }
        try {
            await this.pos.syncAllOrders({
                orders: [this.order()],
                force: true,
                throw: true,
            });
            this.pos.navigate("LrSplitScreen", { orderUuid: this.order().uuid });
        } catch {
            this.pos.notification.add("No se pudo guardar la cuenta para dividir.", {
                type: "danger",
            });
        }
    }

    async sendComanda() {
        const order = this.order();
        if (!this.canSend() || this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            const send =
                this.pos.sendOrderInPreparationUpdateLastChange ||
                this.pos.sendOrderInPreparation;
            await send.call(this.pos, order, { byPassPrint: true });
            await this.pos.syncAllOrders({
                orders: [order],
                force: true,
                throw: true,
            });
            this.pos.notification.add(_t("Comanda enviada a barra y cocina."), {
                type: "success",
            });
        } catch {
            this.pos.notification.add(_t("No se pudo enviar la comanda."), {
                type: "danger",
            });
        } finally {
            this.state.sending = false;
        }
    }

    tableName() {
        const table = this.order()?.table_id;
        return table ? `Mesa ${table.table_number}` : "Barra";
    }

    orderLabel() {
        const order = this.order();
        const name = order?.name;
        return order?.lr_check_label || (name && name !== "/" ? name : "Nueva orden");
    }

    guests() {
        return this.order()?.customer_count || 0;
    }
}

/*
 * Carrito de la mesa en Salón. Panel lateral que solo aparece en
 * FloorScreen cuando la mesa abierta tiene una orden activa: permite ver
 * líneas, notas, comensales y enviar comanda sin entrar al cajero.
 */
export class LrSalonCart extends Component {
    static template = "la_recaida_branding.LrSalonCart";

    setup() {
        this.pos = usePos();
        this.state = proxy({ sending: false });
    }

    order() {
        return this.pos.getOrder();
    }

    table() {
        return this.order()?.table_id;
    }

    visible() {
        const screen = this.pos.router.currentScreen();
        return screen === "FloorScreen" && this.table() && !this.order()?.finalized;
    }

    lines() {
        return this.order()?.lines || [];
    }

    total() {
        return this.order()?.totalDue ?? 0;
    }

    canSend() {
        return Boolean(this.lines().length);
    }

    async sendComanda() {
        const order = this.order();
        if (!this.canSend() || this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            const send =
                this.pos.sendOrderInPreparationUpdateLastChange ||
                this.pos.sendOrderInPreparation;
            await send.call(this.pos, order, { byPassPrint: true });
            await this.pos.syncAllOrders({
                orders: [order],
                force: true,
                throw: true,
            });
            this.pos.notification.add(_t("Comanda enviada a barra y cocina."), {
                type: "success",
            });
        } catch {
            this.pos.notification.add(_t("No se pudo enviar la comanda."), {
                type: "danger",
            });
        } finally {
            this.state.sending = false;
        }
    }

    guests() {
        return this.order()?.customer_count || 0;
    }
}

/*
 * Salón no cobra. El rol del empleado (asignado al alta en Personal) decide
 * quién entra a la pantalla de pago: cashier/manager/restrictive sí; el
 * comandero (supervised) no. La comanda se envía desde cualquier puesto.
 */
const LR_PAY_ROLES = ["cashier", "manager", "restrictive"];

patch(PosStore.prototype, {
    async pay(...args) {
        if (!this.accessRight?.hasEmployeeRole(LR_PAY_ROLES)) {
            this.notification.add(
                _t("El cobro se hace en Punto de venta con un cajero."),
                { type: "warning" }
            );
            return;
        }
        return super.pay(...args);
    },
});

// Cobertura directa de la ruta: un mesero no entra a la pantalla de pago
// ni escribiendo la URL, aunque evitó el botón.
patch(PaymentScreen.prototype, {
    setup() {
        const pos = usePos();
        if (!pos.accessRight?.hasEmployeeRole(LR_PAY_ROLES)) {
            pos.notification.add(
                _t("El cobro se hace en Punto de venta con un cajero."),
                { type: "warning" }
            );
            const page = pos.defaultPage;
            pos.navigate(page.page, page.params);
            return;
        }
        super.setup();
    },
});
