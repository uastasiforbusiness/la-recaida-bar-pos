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
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { TextInputPopup } from "@point_of_sale/app/components/popups/text_input_popup/text_input_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { LR_TOOL_SOURCES } from "@la_recaida_branding/js/tools_screen";
import { lrNotifyError } from "@la_recaida_branding/js/notify";
import {
    LR_SENT_CAP,
    LR_SENT_LINES_KEY,
    changedSinceSend,
    fillLegend,
    legendFromOrder,
    pendingQty,
} from "@la_recaida_branding/js/comanda";
import { lrCanPay, lrCanPayEmployee } from "@la_recaida_employees/js/pos_pay_permission";
import { lrAskApproval } from "@la_recaida_employees/js/pos_approval";

const MODULES = [
    { key: "comandas", label: "Punto de venta", icon: "receipt", title: "Punto de venta", group: "Venta" },
    { key: "cuentas", label: "Cuentas", icon: "list", title: "Cuentas abiertas", group: "Venta" },
    { key: "carta", label: "Carta y precios", icon: "beer", title: "Catálogo y Precios", group: "Venta" },
    { key: "inventario", label: "Inventario", icon: "box", title: "Control de Stock", group: "Operación" },
    { key: "personal", label: "Personal", icon: "users", title: "Personal", group: "Operación" },
    { key: "configuracion", label: "Configuración", icon: "settings", title: "Consola de encargado", group: "Sistema" },
];

// sessionStorage puede estar bloqueado (modo privado, políticas de tablet):
// un acceso sin proteger tumbaria todo el bundle del POS al importarse.
function lrSessionGet(key) {
    try {
        return sessionStorage.getItem(key);
    } catch {
        return null;
    }
}

function lrSessionSet(key, value) {
    try {
        sessionStorage.setItem(key, value);
    } catch {
        // Preferencia solo para esta sesión en memoria.
    }
}

export class LrSidebar extends Component {
    static template = "la_recaida_pos_admin.LrSidebar";

    setup() {
        document.title = _t("Uastasi POS");
        this.pos = usePos();
        // El rail arranca con etiquetas en pantallas de 1280 px o más. La
        // preferencia del operador se recuerda entre recargas. Si el navegador
        // bloquea localStorage, se usa el ancho de la pantalla.
        let railPref = null;
        try {
            railPref = localStorage.getItem("lr_sidebar");
        } catch {
            railPref = null;
        }
        const railExpanded =
            railPref === null ? window.innerWidth >= 1280 : railPref === "expanded";
        document.body.classList.toggle("lr-sidebar-expanded", railExpanded);
        const stored = lrSessionGet("lr_active_module");
        this.state = proxy({
            // "mesas", "impresion" y "caja" fueron módulos/botones propios: se normaliza.
            module:
                !stored || stored === "mesas" || stored === "impresion" || stored === "caja"
                    ? "comandas"
                    : stored,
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

    // Primer módulo de cada grupo: la plantilla pinta ahí el rótulo.
    groupStart(module) {
        const list = this.modules();
        const index = list.findIndex((m) => m.key === module.key);
        return index === 0 || list[index - 1].group !== module.group;
    }

    isLogin() {
        return this.pos.router.currentScreen() === "LoginScreen";
    }

    activeModule() {
        const screen = this.pos.router.currentScreen();
        // El Salón es una vista de Punto de venta: el rail no tiene módulo
        // propio para él (fusión de módulos, 2026-12-11).
        if (screen === "FloorScreen" || screen === "ProductScreen") {
            return "comandas";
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
        if (screen === "TicketScreen") {
            return "cuentas";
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
        lrSessionSet("lr_active_module", module);
    }

    async go(module) {
        if (module === "configuracion") {
            this._setModule(module);
            this.pos.navigate("LrAdminScreen", { tab: "resumen" });
            return;
        }
        this._setModule(module);
        switch (module) {
            case "comandas": {
                // «Punto de venta» es el mostrador (Barra / Para llevar). Una
                // mesa de Salón vive en el plano y no se arrastra aquí: si lo
                // seleccionado es una mesa, se retoma una cuenta flotante
                // abierta o se abre una nueva, y el gate de tipo vuelve a
                // pedir Salón / Barra / Para llevar.
                const current = this.pos.getOrder();
                const floating =
                    current && !current.table_id
                        ? current
                        : this.pos.models["pos.order"].find(
                              (o) => o.state === "draft" && !o.table_id
                          );
                const order = floating || this.pos.addNewOrder();
                this.pos.navigate("ProductScreen", { orderUuid: order.uuid });
                break;
            }
            case "cuentas":
                this.pos.navigate("TicketScreen");
                break;
            case "carta":
                this.pos.navigate("LrCatalogScreen");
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
        const expanded = document.body.classList.toggle("lr-sidebar-expanded");
        try {
            localStorage.setItem("lr_sidebar", expanded ? "expanded" : "collapsed");
        } catch {
            // Preferencia solo para esta sesión.
        }
    }

    async leaveShift() {
        const cashier = this.pos.accessRight?.loggedCashier;
        if (!cashier) {
            return;
        }
        const attempt = async (approval = null) => {
            try {
                const context = { current_cashier_id: cashier.id };
                if (approval) {
                    context.lr_approver_pin = approval.pin;
                    context.lr_approval_reason = approval.reason;
                }
                const kwargs = { context };
                await this.pos.data.orm.call(
                    "hr.employee",
                    "lr_pos_employee_attendance",
                    [this.pos.config.id, cashier.id, "check_out", false],
                    kwargs
                );
                cashier.lr_has_open_attendance = false;
                this.pos.resetCashier();
                this.pos.navigate("LoginScreen");
            } catch (error) {
                const message =
                    error?.data?.message ||
                    error?.message ||
                    "No se pudo cerrar el turno.";
                if (
                    !approval &&
                    /autorizaci[oó]n|encargado|pendientes|No puedes cerrar/i.test(message)
                ) {
                    const ask = await lrAskApproval(this.pos, this.pos.env.services.dialog);
                    if (ask) {
                        return attempt(ask);
                    }
                }
                this.pos.notification.add(message, { type: "warning" });
            }
        };
        await attempt();
    }

    lock() {
        this.pos.resetCashier();
        this.pos.navigate("LoginScreen");
    }
}

export class LrTopbarTitle extends Component {
    static template = "la_recaida_pos_admin.LrTopbarTitle";

    setup() {
        this.pos = usePos();
        this.state = proxy({ tick: Date.now(), drawer: null });
        this.loadDrawer();
        this.refreshTimer = setInterval(() => {
            this.state.tick = Date.now();
            this.loadDrawer();
        }, 20000);
        onWillUnmount(() => clearInterval(this.refreshTimer));
    }

    clockLabel() {
        const now = new Date(this.state.tick);
        const pad = (value) => String(value).padStart(2, "0");
        return `${pad(now.getHours())}:${pad(now.getMinutes())}`;
    }

    shiftLabel() {
        const start = this.pos.session?.start_at;
        if (!start) {
            return "";
        }
        const elapsed = Date.now() - new Date(String(start).replace(" ", "T") + "Z").getTime();
        if (Number.isNaN(elapsed) || elapsed < 0) {
            return "";
        }
        const minutes = Math.floor(elapsed / 60000);
        const hours = Math.floor(minutes / 60);
        const days = Math.floor(hours / 24);
        if (days) {
            return `${days}d ${hours % 24}h`;
        }
        return hours ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
    }

    async loadDrawer() {
        try {
            if (this.pos.session?.state !== "opened") {
                this.state.drawer = null;
                return;
            }
            const orm = this.pos.data?.orm;
            if (!orm) {
                return;
            }
            const rows = await orm.searchRead(
                "lr.pos.cash.drawer",
                [
                    ["session_id", "=", this.pos.session.id],
                    ["state", "in", ["open", "paused"]],
                ],
                ["employee_id", "state"],
                { limit: 1 }
            );
            this.state.drawer = rows[0] || null;
        } catch {
            this.state.drawer = null;
        }
    }

    drawerLabel() {
        if (this.pos.session?.state !== "opened") {
            return false;
        }
        if (!this.state.drawer) {
            return "Sin gaveta";
        }
        return `Gaveta: ${this.state.drawer.employee_id?.[1] || ""}`;
    }

    drawerWarn() {
        return this.pos.session?.state === "opened" && !this.state.drawer;
    }

    title() {
        const screen = this.pos.router.currentScreen();
        if (screen === "LrToolsScreen") {
            const moduleKey = this.pos.router.currentScreenParams().module;
            return LR_TOOL_SOURCES[moduleKey]?.title || "Módulo";
        }
        // Las pantallas con cabecera propia no repiten su título en la barra
        // superior: el nombre vive en un solo lugar.
        const titles = {
            FloorScreen: "Salón · comandero",
            ProductScreen: "",
            LrCatalogScreen: "",
            LrAdminScreen: "",
            LrEmployeeScreen: "",
            LrInventoryScreen: "",
            PaymentScreen: "Cobrar",
            TicketScreen: "Cuentas abiertas",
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

/*
 * Destino y envío de la cuenta (E3). Una cuenta tiene destino si tiene mesa
 * o un nombre de pestaña puesto por el usuario. El nombre automático que
 * `preSyncAllOrders` asigna al sincronizar (tracking_number o pos_reference)
 * no cuenta como destino: es opaco y no identifica al cliente.
 */
function lrIsAutoName(order) {
    const name = order?.floating_order_name;
    if (!name) {
        return false;
    }
    return name === order.tracking_number?.toString() || name === order.pos_reference;
}

function lrHasDestination(order) {
    if (!order) {
        return false;
    }
    if (order.table_id) {
        return true;
    }
    return Boolean(order.floating_order_name) && !lrIsAutoName(order);
}

async function lrClearFloatingName(pos, order) {
    if (order.isSynced) {
        await pos.data.write("pos.order", [order.id], { floating_order_name: "" });
    } else {
        order.floating_order_name = "";
    }
}

// Solo las cuentas con líneas y que no son reembolsos necesitan destino.
function lrNeedsDestination(order) {
    return Boolean(order && order.lines?.length && !order.isRefund);
}

// En Punto de venta, una cuenta sin mesa ni nombre real todavía no tiene
// tipo: el gate de tipo bloquea la carta hasta elegir Salón (mesa),
// Barra o Para llevar (nombre del cliente). Los reembolsos quedan exentos.
function lrNeedsTypeChoice(order) {
    return Boolean(
        order && !order.finalized && !order.isRefund && !order.table_id && !lrHasDestination(order)
    );
}

/*
 * "Ya enviada a estación": alguna línea con `kds_sent_at` (campo que
 * `la_recaida_kds` carga al frontend), alguna prep line del core, o el
 * registro local de este dispositivo tras un envío exitoso.
 */
const LR_SENT_STORAGE_KEY = "lr_sent_order_uuids";

function lrLocalSentUuids() {
    try {
        return new Set(JSON.parse(lrSessionGet(LR_SENT_STORAGE_KEY) || "[]"));
    } catch {
        return new Set();
    }
}

// Cantidad enviada por cuenta y línea (`{ uuid de cuenta: { uuid de línea: qty } }`).
function lrSentLegends() {
    try {
        const stored = JSON.parse(lrSessionGet(LR_SENT_LINES_KEY) || "{}");
        return stored && typeof stored === "object" && !Array.isArray(stored) ? stored : {};
    } catch {
        return {};
    }
}

// El registro no crece sin control: se conservan las últimas cuentas enviadas.
function lrSaveLegends(legends) {
    const keys = Object.keys(legends);
    for (const key of keys.slice(0, Math.max(0, keys.length - LR_SENT_CAP))) {
        delete legends[key];
    }
    lrSessionSet(LR_SENT_LINES_KEY, JSON.stringify(legends));
}

// Leyenda de la cuenta, completada con lo que el servidor ya marcó enviado.
function lrSentLegend(order) {
    if (!order?.uuid) {
        return {};
    }
    const legends = lrSentLegends();
    const legend = legends[order.uuid] || (legends[order.uuid] = {});
    if (fillLegend(order, legend)) {
        lrSaveLegends(legends);
    }
    return legend;
}

function lrPendingQty(order) {
    return pendingQty(order, lrSentLegend(order));
}

function lrChangedSinceSend(order) {
    return changedSinceSend(order, lrSentLegend(order));
}

function lrMarkSentLocally(order) {
    if (!order?.uuid) {
        return;
    }
    const legends = lrSentLegends();
    const legend = legendFromOrder(order);
    if (Object.keys(legend).length) {
        legends[order.uuid] = legend;
    } else {
        delete legends[order.uuid];
    }
    lrSaveLegends(legends);
    const uuids = lrLocalSentUuids();
    uuids.add(order.uuid);
    lrSessionSet(LR_SENT_STORAGE_KEY, JSON.stringify([...uuids]));
}

function lrOrderWasSent(order) {
    if (!order) {
        return false;
    }
    if ((order.lines || []).some((line) => line.kds_sent_at)) {
        return true;
    }
    if (order.prepLines?.length) {
        return true;
    }
    return lrLocalSentUuids().has(order.uuid);
}

// La cuenta se muestra y se imprime en una ventana aparte del navegador:
// verla o guardarla como PDF no depende de la impresora y la orden no cambia.
function lrOpenBillWindow(pos, label, html) {
    const win = window.open("", "_blank", "width=480,height=760");
    if (!win) {
        pos.dialog.add(ConfirmationDialog, {
            title: _t("Permite las ventanas emergentes"),
            body: _t("El navegador bloqueó la cuenta. Habilita las ventanas emergentes para este POS."),
            confirmLabel: _t("Entendido"),
            cancel: false,
        });
        return;
    }
    win.document.open();
    win.document.write(lrBillDocument(label, html));
    win.document.close();
    win.focus();
}

function lrBillDocument(label, html) {
    return [
        "<!doctype html><html lang='es'><head><meta charset='utf-8'>",
        "<title>", String(label).replace(/[<>&]/g, ""), "</title>",
        "<style>body{font:12px Arial,sans-serif;margin:12px;color:#000}",
        "table{width:100%;border-collapse:collapse}",
        "th,td{padding:3px 0;text-align:left}",
        "th:last-child,td:last-child{text-align:right}",
        "h4{margin:0 0 6px;text-align:center}@media print{body{margin:0}}</style>",
        "</head><body>",
        html,
        "<" + "script>window.addEventListener('load',()=>setTimeout(()=>window.print(),80))</" + "script>",
        "</body></html>",
    ].join("");
}

export class LrOrderHeader extends Component {
    static template = "la_recaida_pos_admin.LrOrderHeader";

    setup() {
        this.pos = usePos();
        this.state = proxy({
            sending: false,
            switching: false,
            typeGateOpen: false,
            paying: false,
        });
    }
    order() {
        return this.pos.getOrder();
    }

    canSend() {
        const order = this.order();
        return (
            Boolean(order?.lines?.length) &&
            (Boolean(order.isRefund) || lrHasDestination(order))
        );
    }

    // Lo que falta mandar: líneas nuevas, con más cantidad o cancelaciones.
    pendingChanges() {
        return lrChangedSinceSend(this.order());
    }

    // Ya salió todo y nada cambió: no se ofrece enviar otra vez lo mismo.
    sendable() {
        return this.canSend() && this.pendingChanges();
    }

    sentAlready() {
        const order = this.order();
        return Boolean(order) && lrOrderWasSent(order) && !this.pendingChanges();
    }

    sendHint() {
        const order = this.order();
        if (lrNeedsDestination(order) && !lrHasDestination(order)) {
            return _t("Falta mesa o nombre");
        }
        return "";
    }

    // El plano de mesas es una vista de este módulo: se abre desde aquí. Con
    // una cuenta flotante ya capturada no se ofrece, para no dejarla suelta:
    // esa cuenta se sienta con «Asignar mesa».
    showTables() {
        const order = this.order();
        return (
            this.pos.router.currentScreen() === "ProductScreen" &&
            Boolean(this.pos.models["restaurant.table"]) &&
            (!order?.lines?.length || Boolean(order.table_id))
        );
    }

    goTables() {
        this.pos.navigate("FloorScreen");
    }

    showPay() {
        const order = this.order();
        return Boolean(order?.lines?.length) && !order.finalized;
    }

    showBill() {
        const order = this.order();
        const screen = this.pos.router.currentScreen();
        // En Salón la cuenta se imprime desde el carrito; en Cuentas, el
        // panel derecho no es la cuenta seleccionada sino una nueva.
        if (screen === "FloorScreen" || screen === "TicketScreen") {
            return false;
        }
        return Boolean(order?.lines?.length) && order.state !== "cancel";
    }

    async printBill() {
        const order = this.order();
        if (!this.showBill()) {
            return;
        }
        try {
            if (order.state !== "draft") {
                const config = this.pos.data.models["pos.config"].get(odoo.pos_config_id);
                window.open(
                    `/pos/receipt/${order.id}?company_id=${config.company_id.id}`,
                    "_blank",
                    "noopener"
                );
                return;
            }
            await this.pos.syncAllOrders({ orders: [order], force: true, throw: true });
            const receipt = await this.pos.data.call(
                "pos.order",
                "lr_receipt",
                [order.id]
            );
            lrOpenBillWindow(this.pos, receipt.label, receipt.html);
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo abrir la cuenta"),
                hint: _t("Vuelve a intentarlo. La cuenta sigue como estaba."),
            });
        }
    }

    total() {
        return this.pos.formatCurrency(this.order()?.totalDue ?? 0);
    }

    canPay() {
        return lrCanPay(this.pos);
    }

    async pay() {
        await this.pos.pay();
    }

    // Sin permiso de cobro, el PIN de un cajero autoriza: se cambia la sesión
    // a ese empleado y entra al cobro. El PIN lo valida pos_hr.
    async payWithPin() {
        const order = this.order();
        if (!order?.lines?.length || this.state.paying) {
            return;
        }
        this.state.paying = true;
        try {
            const employee = await this.pos.selectCashier(false, false, false);
            if (!employee) {
                return;
            }
            if (!lrCanPayEmployee(employee)) {
                this.pos.notification.add(
                    _t("Ese PIN no puede cobrar. Llama a un cajero."),
                    { type: "warning" }
                );
                return;
            }
            this.pos.setCashier(employee);
            await this.pos.pay();
        } finally {
            this.state.paying = false;
        }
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
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo preparar la división"),
                hint: _t("Actualiza la cuenta y vuelve a intentar antes de cobrar."),
            });
        }
    }

    async sendComanda() {
        const order = this.order();
        if (!this.sendable() || this.state.sending) {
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
            lrMarkSentLocally(order);
            this.pos.notification.add(_t("Comanda enviada a barra y cocina."), {
                type: "success",
            });
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se envió la comanda"),
                hint: _t("Vuelve a enviarla; solo se imprimen las líneas nuevas."),
            });
        } finally {
            this.state.sending = false;
        }
    }

    // Destino de la cuenta: la mesa o el nombre de la pestaña. Nunca se asume
    // "Barra": una cuenta sin mesa y sin nombre real todavía no tiene destino
    // (el nombre automático al sincronizar no se muestra como si fuera real).
    destination() {
        const order = this.order();
        if (!order) {
            return "Nueva cuenta";
        }
        if (order.table_id) {
            return `Mesa ${order.table_id.table_number}`;
        }
        return lrHasDestination(order) ? order.floating_order_name : "Nueva cuenta";
    }

    orderLabel() {
        const order = this.order();
        if (!order) {
            return "";
        }
        return [order.preset_id?.name, order.lr_check_label].filter(Boolean).join(" · ");
    }

    // La cuenta de mesa es Salón por definición; el tipo solo se elige en
    // cuentas sin mesa y fuera de la lista de cuentas.
    showTypes() {
        const order = this.order();
        return Boolean(
            order &&
                !order.finalized &&
                !order.table_id &&
                this.pos.router.currentScreen() !== "TicketScreen"
        );
    }

    presets() {
        // El m2m de Odoo devuelve los presets por id; el orden de negocio es
        // Salón, Barra, Para llevar. Cualquier preset extra va al final.
        const preferred = ["Salón", "Barra", "Para llevar"];
        const rank = (preset) => {
            const index = preferred.indexOf(preset.name);
            return index === -1 ? preferred.length : index;
        };
        return [...(this.pos.config?.available_preset_ids || [])].sort(
            (a, b) => rank(a) - rank(b)
        );
    }

    presetId() {
        return this.order()?.preset_id?.id || 0;
    }

    currentPresetName() {
        return this.order()?.preset_id?.name || this.pos.config?.default_preset_id?.name || "";
    }

    // El gate es obligatorio en una cuenta nueva sin destino; en una cuenta
    // ya identificada solo se abre a mano desde el botón de tipo.
    needsTypeChoice() {
        return (
            this.pos.router.currentScreen() === "ProductScreen" &&
            lrNeedsTypeChoice(this.order())
        );
    }

    typeGateVisible() {
        return this.needsTypeChoice() || (this.state.typeGateOpen && this.showTypes());
    }

    openTypeGate() {
        if (this.showTypes()) {
            this.state.typeGateOpen = true;
        }
    }

    closeTypeGate() {
        this.state.typeGateOpen = false;
    }

    async choosePreset(preset) {
        let order = this.order();
        if (!order || order.finalized || !preset || this.state.switching) {
            return;
        }
        if (order.preset_id?.id === preset.id) {
            // Barra/Para llevar sin nombre real todavía no es una elección
            // completa (quedó el nombre automático): se sigue abajo para
            // volver a preguntar el nombre en vez de cerrar sin destino.
            const missingName =
                preset.identification === "name" && !order.table_id && !lrHasDestination(order);
            if (!missingName) {
                this.state.typeGateOpen = false;
                // Salón ya aplicado (preset por defecto): elegirlo abre el plano
                // tal como el módulo Salón, para asignar la mesa de inmediato.
                if (preset.identification === "none" && !order.table_id) {
                    this.pos.navigate("FloorScreen");
                }
                return;
            }
        }
        // Tras enviar a estación el tipo no cambia en silencio: solo un
        // encargado, con motivo registrado en lr.pos.operation, puede
        // reetiquetar. La comanda ya salió con el destino anterior.
        let overrideReason = "";
        if (lrOrderWasSent(order)) {
            if (!(await user.hasGroup("point_of_sale.group_pos_manager"))) {
                this.pos.notification.add(
                    _t("La cuenta ya se envió a preparación: el tipo no se puede cambiar."),
                    { type: "warning" }
                );
                return;
            }
            const reason = await makeAwaitable(this.pos.dialog, TextInputPopup, {
                title: _t("Cambio de tipo tras el envío"),
                placeholder: _t("Motivo (queda registrado)"),
                rows: 1,
            });
            if (!reason || !String(reason).trim()) {
                return;
            }
            overrideReason = String(reason).trim();
        }
        this.state.switching = true;
        const previous = order.preset_id;
        try {
            // Volver a Salón quita el nombre de pestaña: la cuenta deja de ser
            // flotante y queda pendiente de asignar mesa. En Barra o Para
            // llevar, un nombre automático tampoco cuenta: se pide el real.
            const clearName =
                Boolean(order.floating_order_name) &&
                (preset.identification === "none" || lrIsAutoName(order));
            if (clearName) {
                await lrClearFloatingName(this.pos, order);
            }
            await this.pos.selectPreset(preset, order, false);
            // El popup de nombre puede cambiar la orden activa (transferir a
            // otra cuenta abierta): las comprobaciones van sobre esa orden.
            order = this.pos.getOrder() || order;
            // Si se canceló el nombre, el tipo no cambia: barra y para llevar
            // siempre llevan identificación. El popup trae precargado el
            // número de seguimiento, así que aceptar sin escribir deja el
            // nombre automático: eso también es cancelar, no un destino.
            if (preset.identification === "name" && !lrHasDestination(order)) {
                const keptAutoName = Boolean(order.floating_order_name) && lrIsAutoName(order);
                if (keptAutoName) {
                    await lrClearFloatingName(this.pos, order);
                    this.pos.notification.add(
                        _t("El número automático no cuenta: escribe el nombre del cliente."),
                        { type: "warning" }
                    );
                }
                const revertTo =
                    previous && previous.id !== preset.id
                        ? previous
                        : this.pos.config.default_preset_id;
                if (revertTo) {
                    order.setPreset(revertTo);
                }
            }
            // El cambio quedó aplicado: registrar el motivo en la operación
            // auditada. Si el registro falla se avisa, pero el cambio no se
            // revierte (la cuenta ya pudo moverse de estación).
            if (overrideReason && order.preset_id?.id === preset.id) {
                try {
                    await this.pos.data.orm.call(
                        "lr.pos.operation",
                        "lr_log_preset_override",
                        [[order.id, overrideReason]]
                    );
                } catch (error) {
                    lrNotifyError(this.pos, error, {
                        title: _t("El tipo cambió, pero no se registró el motivo"),
                        hint: _t("Avisa al encargado para que quede constancia del cambio."),
                    });
                }
            }
            // Gate superado: Salón abre el plano de mesas; Barra/Para llevar
            // ya pidieron el nombre en selectPreset y la carta se desbloquea.
            // Si el nombre se canceló, el preset revirtió y el gate sigue.
            if (order.preset_id?.id === preset.id) {
                if (preset.identification === "none") {
                    this.state.typeGateOpen = false;
                    this.pos.navigate("FloorScreen");
                } else if (lrHasDestination(order)) {
                    this.state.typeGateOpen = false;
                }
            }
        } finally {
            this.state.switching = false;
        }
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
    menuHidden: lrSessionGet("lr_salon_menu_hidden") === "1",
});

/*
 * Carta de la mesa en Salón. Panel aparte que aparece al abrir una mesa:
 * buscador, categorías y productos para añadir a la comanda. El carrito
 * (LrSalonCart) queda solo con lo que el cliente ha pedido.
 */
export class LrSalonMenu extends Component {
    static template = "la_recaida_pos_admin.LrSalonMenu";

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
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo añadir el producto"),
                hint: _t("Revisa la carta o vuelve a intentarlo."),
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
    static template = "la_recaida_pos_admin.LrSalonCart";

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

    showBill() {
        return Boolean(this.table()) && this.lines().length > 0;
    }

    async printBill() {
        const order = this.order();
        if (!this.showBill()) {
            return;
        }
        try {
            await this.pos.syncAllOrders({ orders: [order], force: true, throw: true });
            const receipt = await this.pos.data.call(
                "pos.order",
                "lr_receipt",
                [order.id]
            );
            lrOpenBillWindow(this.pos, receipt.label, receipt.html);
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo abrir la cuenta"),
                hint: _t("Vuelve a intentarlo. La cuenta sigue como estaba."),
            });
        }
    }

    canSend() {
        const order = this.order();
        return (
            Boolean(this.lines().length) &&
            (Boolean(order?.isRefund) || lrHasDestination(order))
        );
    }

    // Lo que falta mandar: líneas nuevas, con más cantidad o cancelaciones.
    pendingChanges() {
        return lrChangedSinceSend(this.order());
    }

    sendable() {
        return this.canSend() && this.pendingChanges();
    }

    sentAlready() {
        const order = this.order();
        return Boolean(order) && lrOrderWasSent(order) && !this.pendingChanges();
    }

    // Una mesa recién abierta no tiene comanda: el botón de envío se marca
    // como pendiente hasta el primer envío.
    unsent() {
        return Boolean(this.lines().length) && !lrOrderWasSent(this.order());
    }

    // Unidades por mandar: el delta de cada línea, no su cantidad total.
    pendingQty() {
        return lrPendingQty(this.order());
    }

    async setGuests() {
        if (this.order()?.finalized) {
            return;
        }
        await this.pos.setCustomerCount(this.order());
    }

    menuHidden() {
        return salonUi.menuHidden;
    }

    // Ocultar la carta no cierra la mesa: la orden y el carrito siguen vivos.
    toggleMenu() {
        salonUi.menuHidden = !salonUi.menuHidden;
        lrSessionSet("lr_salon_menu_hidden", salonUi.menuHidden ? "1" : "0");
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
        if (!this.sendable() || this.state.sending) {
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
            lrMarkSentLocally(order);
            this.pos.notification.add(_t("Comanda enviada a barra y cocina."), {
                type: "success",
            });
            // Enviar cierra la vista de la mesa: el plano vuelve a ser la
            // pantalla visible y la cuenta queda abierta en su mesa.
            this.pos.setOrder(null);
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se envió la comanda"),
                hint: _t("Vuelve a enviarla; solo se imprimen las líneas nuevas."),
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
    static template = "la_recaida_pos_admin.LrSalonAgenda";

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
        } catch (error) {
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo abrir la mesa de la reserva"),
                hint: _t("Actualiza la agenda y vuelve a intentar."),
            });
        } finally {
            this.state.checkingId = null;
        }
    }
}

patch(PosStore.prototype, {
    // La carta es la pantalla de entrada: al abrir una cuenta sin mesa no se
    // pregunta el tipo con el popup nativo. El preset predeterminado se
    // aplica en silencio y el gate de tipo (LrOrderHeader) bloquea la carta
    // hasta elegir Salón, Barra o Para llevar.
    shouldSelectPreset() {
        return false;
    },
    // Abrir una mesa no escribe comensales a mano: se toman de los asientos
    // y se ajustan después desde la píldora del carrito.
    async ensureGuestCustomerCount(order) {
        if (order && !order.finalized && !order.uiState.guestSetted) {
            order.uiState.guestSetted = true;
            if (order.table_id && !order.isSynced) {
                order.setCustomerCount(order.table_id.seats || 1);
            }
        }
        return true;
    },
    // Ni por teclado, escáner o URL se agrega un producto antes de elegir
    // tipo: sin mesa ni nombre no hay movimiento en la carta.
    async addLineToCurrentOrder(...args) {
        const order = this.getOrder();
        if (!order || lrNeedsTypeChoice(order)) {
            this.notification.add(
                _t("Elige el tipo de pedido antes de tomar la comanda."),
                { type: "warning" }
            );
            return;
        }
        return super.addLineToCurrentOrder(...args);
    },
    async pay(...args) {
        if (!lrCanPay(this)) {
            this.notification.add(
                _t("El cobro se hace en Punto de venta con un cajero."),
                { type: "warning" }
            );
            return;
        }
        // Sin mesa ni nombre no hay cobro: la pestaña quedaría huérfana y
        // sin atribución clara (E3; los reembolsos quedan exentos).
        const order = this.getOrder();
        if (lrNeedsDestination(order) && !lrHasDestination(order)) {
            this.notification.add(
                _t("La cuenta no tiene mesa ni nombre. Asígnalos antes de cobrar."),
                { type: "warning" }
            );
            return;
        }
        return super.pay(...args);
    },
});

// Badge "Enviada" en Cuentas (E4): la plantilla de la fila lo consulta.
patch(TicketScreen.prototype, {
    lrWasSent(order) {
        return lrOrderWasSent(order);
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
        // Misma regla que en pay(): ni por URL se cobra una cuenta sin destino.
        const order = pos.getOrder();
        if (lrNeedsDestination(order) && !lrHasDestination(order)) {
            pos.notification.add(
                _t("La cuenta no tiene mesa ni nombre. Asígnalos antes de cobrar."),
                { type: "warning" }
            );
            pos.navigate("ProductScreen", { orderUuid: order.uuid });
            return;
        }
        super.setup();
    },
});

// Cobro (cajero): la cuenta se imprime antes de validar el pago.
patch(PaymentScreen.prototype, {
    async printBill() {
        const header = new LrOrderHeader(this.env, {});
        await header.printBill();
    },
});
