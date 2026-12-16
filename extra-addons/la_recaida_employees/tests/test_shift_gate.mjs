import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

/*
 * Evidencia ejecutada del gate de inicio de turno.
 *
 * Carga los archivos reales del módulo (`pos_shift_gate.js`,
 * `shift_start_screen.js` y `shift_gate_logic.js`) en Node con un shim mínimo
 * de Odoo (patch/PosStore/Component/orm). No es una maqueta de la lógica: se
 * ejecutan las mismas funciones que corren en el POS.
 */

const jsRoot = new URL("../static/src/js/", import.meta.url);

async function importDataSource(relativePath, replacements = []) {
    let source = await readFile(new URL(relativePath, jsRoot), "utf8");
    source = source.replace(/^\/\*\* @odoo-module \*\*\/\s*/u, "");
    for (const [pattern, replacement] of replacements) {
        source = source.replace(pattern, replacement);
    }
    const url = `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
    return import(url);
}

// 1) Cargar la lógica pura y el parche real de PosStore.
const logic = await importDataSource("shift_gate_logic.js");
globalThis.__lrLogic = logic;

const { PosStore } = await (async () => {
    // Stub que reproduce el contrato de PosStore que usa el parche:
    // getter `defaultPage`, `selectCashier` y `navigate`.
    const moduleSource = `
        export class PosStore {
            constructor() {
                this.currentPage = "FloorScreen";
                this.lastNavigation = null;
                this._selectedEmployee = null;
            }
            get defaultPage() {
                return { page: "FloorScreen", params: {} };
            }
            async selectCashier() {
                if (this._selectedEmployee) {
                    this.accessRight = { loggedCashier: this._selectedEmployee };
                    this._selectedEmployee = null;
                    this.navigate(this.defaultPage.page, this.defaultPage.params);
                    return this.accessRight.loggedCashier;
                }
                return this.accessRight?.loggedCashier || null;
            }
            navigate(page, params = {}) {
                this.currentPage = page;
                this.lastNavigation = { page, params };
                return page;
            }
        }
    `;
    const url = `data:text/javascript;base64,${Buffer.from(moduleSource).toString("base64")}`;
    return import(url);
})();
globalThis.__PosStore = PosStore;

const patchStub = `
    function patch(target, methods) {
        // Igual que Odoo: el descriptor original se guarda en un skeleton que
        // pasa a ser el prototipo del objeto parcheado, así super apunta a la
        // implementación original y no se recursa.
        const skeleton = Object.create(Object.getPrototypeOf(target));
        for (const [key, descriptor] of Object.entries(
            Object.getOwnPropertyDescriptors(methods)
        )) {
            const old = Object.getOwnPropertyDescriptor(target, key);
            if (old) {
                Object.defineProperty(skeleton, key, old);
            }
            Object.defineProperty(target, key, descriptor);
        }
        Object.setPrototypeOf(methods, skeleton);
    }
`;

await importDataSource("pos_shift_gate.js", [
    [/^import \{ patch \} from .*;$/m, patchStub],
    [
        /^import \{ PosStore \} from .*;$/m,
        "const PosStore = globalThis.__PosStore;",
    ],
    [
        /^import \{[\s\S]*?\} from "\.\/shift_gate_logic";$/m,
        "const { SHIFT_SCREEN, lrGateTarget, lrShiftRequired } = globalThis.__lrLogic;",
    ],
]);

// 2) Cargar la pantalla real con stubs de OWL/registry/orm.
globalThis.odoo = { pos_config_id: 7 };
globalThis.__lrApprovalCalls = 0;
globalThis.__lrNextApproval = null;

const screenStubs = `
    class Component {}
    const onMounted = () => {};
    const onWillUnmount = () => {};
    const proxy = (value) => value;
    const registry = {
        category() {
            return { add() {} };
        },
    };
    let __currentPos = null;
    const usePos = () => __currentPos;
    function errorMessage(error, fallback) {
        return error?.data?.message || error?.message || fallback;
    }
    async function lrAskApproval() {
        globalThis.__lrApprovalCalls += 1;
        return globalThis.__lrNextApproval;
    }
    globalThis.__setCurrentPos = (pos) => { __currentPos = pos; };
`;

const screenModule = await importDataSource("shift_start_screen.js", [
    [/^import \{ Component[\s\S]*?\} from "@odoo\/owl";$/m, screenStubs],
    [/^import \{ registry \} from .*;$/m, ""],
    [/^import \{ usePos \} from .*;$/m, ""],
    [/^import \{ errorMessage \} from .*;$/m, ""],
    [/^import \{ lrAskApproval \} from .*;$/m, ""],
    [
        /^import \{ lrOfflineAllowsPos \} from "\.\/shift_gate_logic";$/m,
        "const { lrOfflineAllowsPos } = globalThis.__lrLogic;",
    ],
]);

const { LrShiftStartScreen } = screenModule;

function backendStatus(overrides = {}) {
    // Mismo contrato que devuelve `hr.employee.lr_pos_status` en Python.
    return {
        employee_id: 11,
        attendance_state: "checked_out",
        check_in: false,
        turno_pending: false,
        has_open_attendance: false,
        can_operate: false,
        ...overrides,
    };
}

function makePos({ modulePosHr = true, cashier } = {}) {
    const pos = new PosStore();
    pos.config = { id: 7, name: "POS Gate", module_pos_hr: modulePosHr };
    pos.accessRight = { loggedCashier: cashier };
    pos.router = { currentScreen: () => pos.currentPage };
    pos.notification = { add() {} };
    pos.resetCashier = () => {
        pos.accessRight = { loggedCashier: null };
    };
    pos.env = { services: { dialog: {}, notification: pos.notification } };
    return pos;
}

function makeCashier(overrides = {}) {
    return {
        id: 11,
        name: "Cajero Gate",
        lr_has_open_attendance: false,
        lr_can_pay: true,
        lr_can_take_orders: true,
        ...overrides,
    };
}

function makeScreen(pos, orm) {
    globalThis.__setCurrentPos(pos);
    const screen = Object.create(LrShiftStartScreen.prototype);
    screen.pos = pos;
    screen.orm = orm;
    screen.state = {
        loading: true,
        busy: false,
        error: "",
        status: null,
        offline: false,
    };
    return screen;
}

test("tras el PIN sin asistencia: pantalla de turno y navegación bloqueada", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    assert.equal(logic.lrShiftRequired(pos), true);
    assert.equal(pos.defaultPage.page, "LrShiftStartScreen");

    for (const page of [
        "FloorScreen",
        "LrCatalogScreen",
        "ProductScreen",
        "PaymentScreen",
        "LrAdminScreen",
    ]) {
        pos.navigate(page, { orderUuid: "abc" });
        assert.equal(pos.currentPage, "LrShiftStartScreen", `bloqueó ${page}`);
        assert.equal(pos.lastNavigation.page, "LrShiftStartScreen");
    }
    // Login y la propia pantalla de turno siguen permitidos.
    pos.navigate("LrShiftStartScreen", {});
    assert.equal(pos.currentPage, "LrShiftStartScreen");
    pos.navigate("LoginScreen", {});
    assert.equal(pos.currentPage, "LoginScreen");
    // Con module_pos_hr apagado el gate no aplica.
    const legacyPos = makePos({ modulePosHr: false, cashier: makeCashier() });
    legacyPos.navigate("FloorScreen");
    assert.equal(legacyPos.currentPage, "FloorScreen");
});

test("la UI consume el contrato de lr_pos_status y bloquea si has_open_attendance=false", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    const calls = [];
    const orm = {
        async call(model, method, args, kwargs = {}) {
            calls.push({ model, method, args, kwargs });
            if (model === "hr.employee" && method === "lr_pos_status") {
                return backendStatus();
            }
            throw new Error("llamada inesperada");
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].args, [7]);
    assert.deepEqual(calls[0].kwargs.context, { current_cashier_id: 11 });
    assert.equal(screen.state.status.has_open_attendance, false);
    assert.equal(screen.state.status.can_operate, false);
    assert.equal(pos.currentPage, "FloorScreen"); // aún no navega
    assert.equal(pos.defaultPage.page, "LrShiftStartScreen");
    pos.navigate("ProductScreen");
    assert.equal(pos.currentPage, "LrShiftStartScreen");
});

test("tras fichar se actualiza el estado local, se relee el backend y se desbloquea piso/carta/cobro", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    let checkedIn = false;
    const calls = [];
    const orm = {
        async call(model, method, args, kwargs = {}) {
            calls.push({ model, method, args, kwargs });
            if (model === "hr.employee" && method === "lr_pos_status") {
                return checkedIn
                    ? backendStatus({
                          attendance_state: "checked_in",
                          has_open_attendance: true,
                          can_operate: true,
                      })
                    : backendStatus();
            }
            if (model === "hr.employee" && method === "lr_pos_employee_attendance") {
                assert.deepEqual(args, [7, 11, "check_in", false]);
                assert.deepEqual(kwargs.context, { current_cashier_id: 11 });
                checkedIn = true;
                return { employees: [] };
            }
            throw new Error(`llamada inesperada ${model}.${method}`);
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    assert.equal(pos.defaultPage.page, "LrShiftStartScreen");
    await screen.startShift();
    assert.equal(checkedIn, true);
    assert.equal(cashier.lr_has_open_attendance, true);
    assert.equal(screen.state.error, "");
    assert.equal(screen.state.status.has_open_attendance, true);
    assert.equal(screen.state.status.attendance_state, "checked_in");
    assert.equal(screen.state.status.can_operate, true);
    assert.equal(pos.defaultPage.page, "FloorScreen");
    for (const page of ["FloorScreen", "LrCatalogScreen", "PaymentScreen"]) {
        pos.navigate(page);
        assert.equal(pos.currentPage, page, `desbloqueó ${page}`);
    }
    // Se releó el estado del servidor tras el fichaje.
    assert.equal(
        calls.filter((call) => call.method === "lr_pos_status").length,
        2
    );
});

test("override de encargado: PIN y motivo en el contexto y reintento sin bloquear", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    let attempts = 0;
    const calls = [];
    const orm = {
        async call(model, method, args, kwargs = {}) {
            calls.push({ model, method, args, kwargs });
            if (model === "hr.employee" && method === "lr_pos_status") {
                return attempts
                    ? backendStatus({
                          attendance_state: "checked_in",
                          has_open_attendance: true,
                          can_operate: true,
                      })
                    : backendStatus();
            }
            if (model === "hr.employee" && method === "lr_pos_employee_attendance") {
                attempts += 1;
                if (attempts === 1) {
                    const error = new Error(
                        "Para iniciar turno sin turno confirmado necesitas autorización de un encargado."
                    );
                    throw error;
                }
                return { employees: [] };
            }
            throw new Error(`llamada inesperada ${model}.${method}`);
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    globalThis.__lrApprovalCalls = 0;
    globalThis.__lrNextApproval = { pin: "4826", reason: "Reemplazo urgente" };
    await screen.startShift();
    assert.equal(globalThis.__lrApprovalCalls, 1);
    const attendanceCalls = calls.filter(
        (call) => call.method === "lr_pos_employee_attendance"
    );
    assert.equal(attendanceCalls.length, 2);
    assert.deepEqual(attendanceCalls[0].kwargs.context, {
        current_cashier_id: 11,
    });
    assert.deepEqual(attendanceCalls[1].kwargs.context, {
        current_cashier_id: 11,
        lr_approver_pin: "4826",
        lr_approval_reason: "Reemplazo urgente",
    });
    assert.equal(cashier.lr_has_open_attendance, true);
    assert.equal(screen.state.error, "");
    assert.equal(pos.defaultPage.page, "FloorScreen");
    pos.navigate("PaymentScreen");
    assert.equal(pos.currentPage, "PaymentScreen");
});

test("override cancelado o rechazo del servidor permanece en la pantalla de turno", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    let attempts = 0;
    const orm = {
        async call(model, method, args, kwargs = {}) {
            if (model === "hr.employee" && method === "lr_pos_status") {
                return backendStatus();
            }
            if (model === "hr.employee" && method === "lr_pos_employee_attendance") {
                attempts += 1;
                if (attempts <= 2) {
                    throw new Error(
                        "Para iniciar turno sin turno confirmado necesitas autorización de un encargado."
                    );
                }
                throw new Error("El turno no pertenece a este punto de venta.");
            }
            throw new Error("llamada inesperada");
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    globalThis.__lrApprovalCalls = 0;
    globalThis.__lrNextApproval = null; // el encargado cancela el diálogo
    await screen.startShift();
    assert.equal(globalThis.__lrApprovalCalls, 1);
    assert.equal(attempts, 1);
    assert.match(screen.state.error, /autorización de un encargado/);
    assert.equal(cashier.lr_has_open_attendance, false);
    assert.equal(pos.defaultPage.page, "LrShiftStartScreen");
    // Un rechazo distinto no reintenta y deja el mensaje visible.
    await screen.startShift();
    assert.equal(attempts, 2);
    assert.match(screen.state.error, /autorización de un encargado/);
    assert.equal(pos.defaultPage.page, "LrShiftStartScreen");
});

test("turno pendiente publicado se confirma antes de fichar", async () => {
    const cashier = makeCashier();
    const pos = makePos({ cashier });
    const calls = [];
    let confirmed = false;
    let checkedIn = false;
    const orm = {
        async call(model, method, args, kwargs = {}) {
            calls.push({ model, method, args, kwargs });
            if (method === "lr_pos_status") {
                return backendStatus({
                    turno_pending: confirmed
                        ? false
                        : { turno_id: 33, confirmed: false },
                    has_open_attendance: checkedIn,
                    can_operate: checkedIn,
                });
            }
            if (model === "lr.turno.asignado" && method === "lr_pos_turno_confirm") {
                assert.deepEqual(args, [7, 33]);
                confirmed = true;
                return true;
            }
            if (method === "lr_pos_employee_attendance") {
                checkedIn = true;
                return { employees: [] };
            }
            throw new Error("llamada inesperada");
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    assert.equal(screen.pending.turno_id, 33);
    await screen.startShift();
    assert.equal(confirmed, true);
    assert.equal(checkedIn, true);
    assert.equal(cashier.lr_has_open_attendance, true);
    assert.equal(pos.defaultPage.page, "FloorScreen");
    const names = calls.map((call) => call.method);
    assert.ok(names.indexOf("lr_pos_turno_confirm") < names.indexOf("lr_pos_employee_attendance"));
});

test("offline: solo entra si el estado cacheado dice asistencia abierta; si no bloquea con aviso", async () => {
    const offlineOrm = {
        async call() {
            throw new Error("NetworkError");
        },
    };
    // Cacheado sin asistencia: aviso y sigue bloqueado.
    const closedCashier = makeCashier({ lr_has_open_attendance: false });
    const closedPos = makePos({ cashier: closedCashier });
    const closedScreen = makeScreen(closedPos, offlineOrm);
    await closedScreen.refresh();
    assert.equal(closedScreen.state.offline, true);
    assert.match(closedScreen.state.error, /Sin conexión/);
    assert.equal(closedScreen.state.status.has_open_attendance, false);
    assert.equal(closedPos.defaultPage.page, "LrShiftStartScreen");
    closedPos.navigate("FloorScreen");
    assert.equal(closedPos.currentPage, "LrShiftStartScreen");

    // Cacheado con asistencia abierta: permite entrar al POS.
    const openCashier = makeCashier({ lr_has_open_attendance: true });
    const openPos = makePos({ cashier: openCashier });
    const openScreen = makeScreen(openPos, offlineOrm);
    await openScreen.refresh();
    assert.equal(openScreen.state.offline, true);
    assert.equal(openPos.currentPage, "FloorScreen");
    assert.equal(openPos.defaultPage.page, "FloorScreen");
    openPos.navigate("PaymentScreen");
    assert.equal(openPos.currentPage, "PaymentScreen");
});

test("si el backend ya ve asistencia abierta, la pantalla sincroniza el campo local y desbloquea", async () => {
    const cashier = makeCashier({ lr_has_open_attendance: false });
    const pos = makePos({ cashier });
    const orm = {
        async call(model, method) {
            if (method === "lr_pos_status") {
                return backendStatus({
                    attendance_state: "checked_in",
                    has_open_attendance: true,
                    can_operate: true,
                });
            }
            throw new Error("llamada inesperada");
        },
    };
    const screen = makeScreen(pos, orm);
    await screen.refresh();
    assert.equal(cashier.lr_has_open_attendance, true);
    assert.equal(pos.currentPage, "FloorScreen");
    assert.equal(pos.defaultPage.page, "FloorScreen");
    pos.navigate("FloorScreen");
    assert.equal(pos.currentPage, "FloorScreen");
});

test("cambio de cajero por PIN: si el nuevo empleado no tiene asistencia redirige al inicio de turno", async () => {
    const pos = makePos({ cashier: null });
    const newCashier = makeCashier({ id: 22, name: "Cajero Nuevo" });
    pos._selectedEmployee = newCashier;
    const employee = await pos.selectCashier(false, false, false);
    assert.equal(employee, newCashier);
    assert.equal(pos.accessRight.loggedCashier, newCashier);
    assert.equal(pos.currentPage, "LrShiftStartScreen");
    // Con asistencia abierta el cambio de cajero sigue normal.
    const pos2 = makePos({ cashier: null });
    const readyCashier = makeCashier({ id: 23, lr_has_open_attendance: true });
    pos2._selectedEmployee = readyCashier;
    await pos2.selectCashier(false, false, false);
    assert.equal(pos2.accessRight.loggedCashier, readyCashier);
    assert.equal(pos2.currentPage, "FloorScreen");
});
