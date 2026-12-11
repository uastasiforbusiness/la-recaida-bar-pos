/** @odoo-module **/
/*
 * Registro del modelo de menús en el POS. Sin esta clase, Odoo descarga los
 * registros de `lr.pos.menu` pero no los expone en `pos.models`.
 */
import { registry } from "@web/core/registry";
import { Base } from "@point_of_sale/app/models/related_models";

export class LrPosMenu extends Base {
    static pythonModel = "lr.pos.menu";
}

registry.category("pos_available_models").add(LrPosMenu.pythonModel, LrPosMenu);
