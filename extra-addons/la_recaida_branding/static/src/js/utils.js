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

/*
 * El POS abre aunque el service worker no se registre.
 *
 * `point_of_sale/main.js` llama a `navigator.serviceWorker.register()` sin
 * capturar el rechazo. Si el navegador no confía en el certificado o la red
 * falla al arrancar, ese rechazo llega al servicio de errores de Odoo, que
 * formatea una traza inexistente (`DOMException` no tiene `stack`) y muestra
 * el diálogo «¡Vaya!» antes de la pantalla de NIP: el cajero no puede entrar.
 * Sin service worker el POS solo pierde la caché offline; el cobro no depende
 * de ella. Este archivo se carga antes de `main.js`.
 */
const serviceWorker = navigator.serviceWorker;

if (serviceWorker && typeof serviceWorker.register === "function") {
    const register = serviceWorker.register.bind(serviceWorker);
    // Registro inerte con la forma que espera main.js: installing.postMessage.
    const idleRegistration = () => ({
        installing: { state: "redundant", postMessage() {} },
        waiting: null,
        active: null,
        scope: "",
        update: async () => undefined,
        unregister: async () => false,
        addEventListener() {},
        removeEventListener() {},
    });
    serviceWorker.register = (scriptURL, options) =>
        register(scriptURL, options).catch((error) => {
            console.warn(
                "[La Recaída POS] el POS sigue sin caché offline: no se registró el service worker.",
                error
            );
            return idleRegistration();
        });
}
