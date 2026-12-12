/** @odoo-module **/
/*
 * La Recaída Bar — evidencia de PIN incorrecto.
 *
 * En Odoo 20 el PIN del POS se compara en el cliente, así que el servidor no
 * ve el intento fallido. Este parche reporta el fallo sin guardar el PIN ni su
 * hash y sin bloquear la pantalla: si el reporte falla, el POS sigue igual.
 */

import { patch } from "@web/core/utils/patch";
import { PosAccessRightPlugin } from "@point_of_sale/app/plugins/access_right_plugin";
import { PosStore } from "@point_of_sale/app/services/pos_store";

function reportPinFailure(source) {
    const orm = source?.data?.orm;
    const configId = source?.config?.id;
    if (!orm || !configId) {
        return;
    }
    // Fire-and-forget: el intento fallido nunca debe romper el login ni el cobro.
    orm.call("pos.config", "lr_audit_report_pin_failure", [configId]).catch(() => {});
}

patch(PosStore.prototype, {
    async selectCashier(pin = false, login = false, list = false) {
        const result = await super.selectCashier(pin, login, list);
        if (pin && !result) {
            reportPinFailure(this);
        }
        return result;
    },
});

patch(PosAccessRightPlugin.prototype, {
    async checkPin(employee, pin = false) {
        const result = await super.checkPin(employee, pin);
        if (!result) {
            reportPinFailure(this);
        }
        return result;
    },
});
