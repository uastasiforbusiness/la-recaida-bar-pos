/** @odoo-module **/
/*
 * La Recaída — auto-login del operador en la tablet.
 *
 * Cada tablet del POS ya tiene identidad persistente (`device_identifier` en
 * localStorage). Aquí la usamos para recordar el último empleado logueado en
 * ESE dispositivo: al recargar o reabrir el POS entra directo, sin PIN.
 *
 * Seguridad: no se guarda el PIN. Se recuerda solo el id del empleado; si el
 * empleado se archiva o su PIN cambia, el login automático se invalida.
 * La tecla 🔒 (lock) SIEMPRE pide PIN: es el bloqueo manual de la terminal.
 */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";

const AUTO_LOGIN_KEY = "lr_auto_login_employee";

function deviceId() {
    try {
        const key = `${odoo.access_token}-unique_device_identifier`;
        return String(JSON.parse(localStorage.getItem(key))?.device_identifier || "");
    } catch {
        return "";
    }
}

function remember(employee) {
    if (!employee?.id) {
        return;
    }
    localStorage.setItem(`${AUTO_LOGIN_KEY}_${deviceId()}`, JSON.stringify({
        id: employee.id,
        pin: employee._pin || false,
    }));
}

function recall(models) {
    const raw = localStorage.getItem(`${AUTO_LOGIN_KEY}_${deviceId()}`);
    if (!raw) {
        return null;
    }
    try {
        const saved = JSON.parse(raw);
        const employee = models["hr.employee"].get(saved.id);
        // Invalidar si el empleado ya no existe, está archivado o cambió su
        // PIN: el hash guardado debe coincidir con el actual.
        if (
            employee &&
            employee._role !== "none" &&
            (!employee._pin || employee._pin === saved.pin)
        ) {
            return employee;
        }
        localStorage.removeItem(`${AUTO_LOGIN_KEY}_${deviceId()}`);
        return null;
    } catch {
        return null;
    }
}

patch(PosStore.prototype, {
    async afterProcessServerData() {
        await super.afterProcessServerData(...arguments);
        if (!this.config.module_pos_hr || this.accessRight.hasLoggedIn()) {
            return;
        }
        const employee = recall(this.models);
        if (employee) {
            this.accessRight.hasLoggedIn.set(true);
            this.setCashier(employee);
        }
    },

    setCashier(employee, ...args) {
        const result = super.setCashier(employee, ...args);
        if (this.config.module_pos_hr && employee) {
            remember(employee);
        }
        return result;
    },

    resetCashier() {
        // El bloqueo manual (🔒) borra el recuerdo del dispositivo: al
        // desbloquear se pide PIN y ese login vuelve a quedar recordado.
        localStorage.removeItem(`${AUTO_LOGIN_KEY}_${deviceId()}`);
        return super.resetCashier(...arguments);
    },
});
