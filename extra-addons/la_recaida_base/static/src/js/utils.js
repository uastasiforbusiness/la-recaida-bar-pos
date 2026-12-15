/** @odoo-module **/
/* Utilidades POS sin dependencia de identidad ni de pantallas concretas. */

export function errorMessage(error, fallback) {
    return error?.data?.message || error?.message || fallback;
}

export function toInt(value, fallback = 0) {
    const parsed = parseInt(value, 10);
    return Number.isFinite(parsed) ? parsed : fallback;
}

export function initial(name) {
    return String(name || "?").trim().charAt(0).toUpperCase() || "?";
}
