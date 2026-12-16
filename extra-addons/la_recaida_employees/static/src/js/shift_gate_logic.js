/*
 * La Recaída Bar — decisiones puras del gate de inicio de turno.
 *
 * Sin imports de Odoo para poder probarse con `node --test` ejecutando el
 * mismo código que corre en el POS (`pos_shift_gate.js` /
 * `shift_start_screen.js`).
 */

export const SHIFT_SCREEN = "LrShiftStartScreen";

export function lrShiftRequired({ config, accessRight } = {}) {
    if (!config?.module_pos_hr) {
        return false;
    }
    const cashier = accessRight?.loggedCashier;
    return Boolean(cashier) && cashier.lr_has_open_attendance === false;
}

export function lrGateTarget(pos, page) {
    if (page === "LoginScreen" || page === SHIFT_SCREEN || !lrShiftRequired(pos)) {
        return page;
    }
    return SHIFT_SCREEN;
}

export function lrOfflineAllowsPos(cashier) {
    return cashier?.lr_has_open_attendance === true;
}
