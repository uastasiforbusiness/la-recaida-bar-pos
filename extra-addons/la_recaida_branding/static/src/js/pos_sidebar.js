/** @odoo-module **/
/*
 * La Recaída Bar — shell del POS (rail de módulos, título de pantalla y
 * cabecera de la orden). Replica la estructura del design system de Stitch
 * sobre el POS nativo de Odoo, sin sustituir la lógica de venta.
 */

import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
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
 * Estado de UI compartido por los dos paneles de Salón: la carta se puede
 * ocultar sin cerrar la mesa y la preferencia sobrevive a la navegación.
 */
const salonUi = proxy({
    menuHidden: sessionStorage.getItem("lr_salon_menu_hidden") === "1",
});

/*
 * Carta de la mesa en Salón. Panel aparte que aparece al abrir una mesa:
 * buscador, categorías y productos para añadir a la comanda. El carrito
 * (LrSalonCart) queda solo con lo que el cliente ha pedido.
 */
export class LrSalonMenu extends Component {
    static template = "la_recaida_branding.LrSalonMenu";

    setup() {
        this.pos = usePos();
        this.state = proxy({ adding: false, query: "", categoryId: 0 });
    }

    order() {
        return this.pos.getOrder();
    }

    table() {
        return this.order()?.table_id;
    }

    visible() {
        const screen = this.pos.router.currentScreen();
        return (
            screen === "FloorScreen" &&
            Boolean(this.table()) &&
            !this.order()?.finalized &&
            !salonUi.menuHidden
        );
    }

    categories() {
        return this.pos.models["pos.category"]
            .filter((c) => !c.parent_id)
            .sort((a, b) => (a.sequence || 0) - (b.sequence || 0));
    }

    setCategory(categoryId) {
        this.state.categoryId = categoryId;
    }

    onQueryInput(ev) {
        this.state.query = ev.target.value || "";
    }

    products() {
        const query = this.state.query.trim().toLowerCase();
        const categoryId = this.state.categoryId;
        return this.pos.productsToDisplay.filter((product) => {
            if (
                query &&
                !product.searchString?.includes(query) &&
                !(product.name || "").toLowerCase().includes(query)
            ) {
                return false;
            }
            if (!categoryId) {
                return true;
            }
            const category = this.pos.models["pos.category"].get(categoryId);
            const ids = new Set((category?.getAllChildren() || []).map((c) => c.id));
            return (product.pos_categ_ids || []).some((c) =>
                ids.has(typeof c === "number" ? c : c.id)
            );
        });
    }

    productPrice(product) {
        return product.displayPriceUnit || "";
    }

    async addProduct(product) {
        const order = this.order();
        if (!order || order.finalized || this.state.adding) {
            return;
        }
        if (!(await this.pos.canAddProductToCurrentOrder(product))) {
            return;
        }
        this.state.adding = true;
        try {
            await this.pos.addLineToCurrentOrder({ product_tmpl_id: product }, {});
        } catch {
            this.pos.notification.add(_t("No se pudo añadir el producto a la mesa."), {
                type: "danger",
            });
        } finally {
            this.state.adding = false;
        }
    }
}

/*
 * Carrito de la mesa en Salón. Panel derecho que solo aparece en
 * FloorScreen cuando hay una mesa abierta: únicamente las líneas pedidas,
 * cantidades ±, total y Enviar comanda. Nunca cobra ni navega a Punto de
 * venta.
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

    menuHidden() {
        return salonUi.menuHidden;
    }

    // Ocultar la carta no cierra la mesa: la orden y el carrito siguen vivos.
    toggleMenu() {
        salonUi.menuHidden = !salonUi.menuHidden;
        sessionStorage.setItem("lr_salon_menu_hidden", salonUi.menuHidden ? "1" : "0");
    }

    // En Odoo 20 quantityStr es un objeto {qtyStr, ...}, no texto: sin esto
    // la plantilla pinta "[object Object]".
    qtyStr(line) {
        return line.quantityStr?.qtyStr ?? line.getQuantity();
    }

    changeQty(line, delta) {
        const order = this.order();
        if (!order || order.finalized || !line) {
            return;
        }
        const qty = line.getQuantity() + delta;
        if (qty <= 0) {
            order.removeOrderline(line);
        } else {
            line.setQuantity(qty);
        }
    }

    async closeCart() {
        if (!this.order()) {
            return;
        }
        // Cerrar el panel no debe borrar una orden local aún no sincronizada.
        this.pos.setOrder(null);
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

export class LrSalonAgenda extends Component {
    static template = "la_recaida_branding.LrSalonAgenda";

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this.state = proxy({
            loading: true,
            reservations: [],
            query: "",
            filter: "all",
            date: this.today(),
            error: "",
            checkingId: null,
        });
        this.refreshTimer = null;
        onMounted(() => {
            this.load();
            this.refreshTimer = setInterval(() => this.load(), 120000);
        });
        onWillUnmount(() => clearInterval(this.refreshTimer));
    }

    today() {
        const date = new Date();
        const pad = (value) => String(value).padStart(2, "0");
        return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    }

    visible() {
        return (
            this.pos.router.currentScreen() === "FloorScreen" &&
            !this.pos.getOrder()?.table_id
        );
    }

    async load() {
        if (!this.orm) {
            this.state.loading = false;
            this.state.error = "El servicio de reservas no está disponible.";
            return;
        }
        try {
            const data = await this.orm.call("pos.config", "lr_reservations_data", [
                this.pos.config.id,
            ]);
            this.state.reservations = data?.reservations || [];
            this.applyTableStates(data?.tables || []);
            this.state.error = "";
        } catch {
            this.state.error = "No se pudo cargar la agenda.";
        } finally {
            this.state.loading = false;
        }
    }

    // La ventana de reserva es corta (60 min antes del inicio), así que la
    // tarjeta debe refrescarse: los datos del POS se cargaron al abrir sesión.
    applyTableStates(rows) {
        const model = this.pos.models["restaurant.table"];
        if (!model) {
            return;
        }
        for (const row of rows) {
            const table = model.get(row.id);
            if (!table) {
                continue;
            }
            table.lr_reservation_state = row.state || false;
            table.lr_reservation_label = row.label || false;
            table.lr_reservation_party_size = row.party_size || 0;
            table.lr_floor_state = row.floor_state || false;
            table.lr_floor_state_note = row.floor_state_note || false;
        }
    }

    onSearch(ev) {
        this.state.query = ev.target.value || "";
    }

    onDateChange(ev) {
        this.state.date = ev.target.value || this.today();
    }

    setFilter(filter) {
        this.state.filter = filter;
    }

    reservations() {
        const query = this.state.query.trim().toLocaleLowerCase();
        return this.state.reservations
            .filter((reservation) => reservation.start?.slice(0, 10) === this.state.date)
            .filter((reservation) => this.state.filter === "all" || reservation.state === this.state.filter)
            .filter((reservation) =>
                !query ||
                String(reservation.name || "").toLocaleLowerCase().includes(query) ||
                String(reservation.table_number || "").includes(query)
            )
            .sort((left, right) => left.start.localeCompare(right.start));
    }

    time(reservation) {
        return reservation.start?.slice(11) || "--:--";
    }

    async checkIn(reservation) {
        if (this.state.checkingId) {
            return;
        }
        const table = this.pos.models["restaurant.table"].get(reservation.table_id);
        if (!table) {
            return;
        }
        if (table.getOrders().some((order) => !order.finalized)) {
            this.pos.notification.add(_t("La mesa ya tiene una cuenta abierta."), {
                type: "warning",
            });
            return;
        }
        this.state.checkingId = reservation.id;
        try {
            await this.pos.setTableFromUi(table);
            const order = this.pos.getOrder();
            if (order?.table_id?.id === table.id && !order.finalized) {
                order.setCustomerCount(reservation.party_size || 1);
                this.pos.addPendingOrder([order.id]);
                this.pos.syncAllOrders();
            }
        } catch {
            this.pos.notification.add(_t("No se pudo abrir la mesa de la reserva."), {
                type: "danger",
            });
        } finally {
            this.state.checkingId = null;
        }
    }
}

/*
 * Salón no cobra. El rol del empleado (asignado al alta en Personal) decide
 * quién entra a la pantalla de pago: cashier/manager/restrictive sí; el
 * comandero (supervised) no. La comanda se envía desde cualquier puesto.
 */
const LR_PAY_ROLES = ["cashier", "manager", "restrictive"];

function lrCanPay(pos) {
    const emp = pos.getCashier?.() || pos.models?.["hr.employee"]?.get(pos.get_cashier_id?.());
    if (emp && typeof emp.lr_can_pay === "boolean") return emp.lr_can_pay;
    return pos.accessRight?.hasEmployeeRole(LR_PAY_ROLES) || false;
}

patch(PosStore.prototype, {
    async pay(...args) {
        if (!lrCanPay(this)) {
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
        if (!lrCanPay(pos)) {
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
