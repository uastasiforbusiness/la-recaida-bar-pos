/** @odoo-module **/
/*
 * La Recaída Bar — permiso visual de cobro.
 *
 * Salón no cobra. El rol del empleado (asignado al alta en Personal) decide
 * quién entra a la pantalla de pago: cashier/manager/restrictive sí; el
 * comandero (supervised) no. La comanda se envía desde cualquier puesto.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";

const LR_PAY_ROLES = ["cashier", "manager", "restrictive"];

export function lrCanPayEmployee(employee) {
    if (!employee) {
        return false;
    }
    if (employee.lr_has_open_attendance === false) {
        return false;
    }
    if (typeof employee.lr_can_pay === "boolean") {
        return employee.lr_can_pay;
    }
    return LR_PAY_ROLES.includes(employee._role);
}

export function lrCanPay(pos) {
    const emp = pos.getCashier?.() || pos.models?.["hr.employee"]?.get(pos.get_cashier_id?.());
    if (emp && (emp.lr_has_open_attendance === false || typeof emp.lr_can_pay === "boolean")) {
        return lrCanPayEmployee(emp);
    }
    return pos.accessRight?.hasEmployeeRole(LR_PAY_ROLES) || false;
}

// El botón nativo de cobro no se oculta solo: se retira del DOM por CSS
// cuando la sesión no puede cobrar, así el único cobro posible es el PIN.
export function lrApplyPayPermission(pos) {
    document.body.classList.toggle("lr-no-pay", !lrCanPay(pos));
}

patch(PosStore.prototype, {
    // Quien cobra depende del PIN de la sesión: al entrar o salir un empleado
    // se recalcula si el cobro está disponible en la pantalla de venta.
    setCashier(...args) {
        const result = super.setCashier(...args);
        lrApplyPayPermission(this);
        return result;
    },
    resetCashier(...args) {
        const result = super.resetCashier(...args);
        lrApplyPayPermission(this);
        return result;
    },
});
