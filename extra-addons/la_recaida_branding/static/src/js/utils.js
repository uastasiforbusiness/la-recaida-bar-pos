/** @odoo-module **/
/*
 * La Recaída Bar — utilidades compartidas por las pantallas del POS.
 *
 * Los módulos que la importan ya declaran `la_recaida_branding` en depends,
 * así que no se añade ninguna dependencia nueva.
 */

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
