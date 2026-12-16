/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { GeneratePrinterData } from "@point_of_sale/app/utils/printer/generate_printer_data";

patch(GeneratePrinterData.prototype, {
    generateReceiptData() {
        const data = super.generateReceiptData(...arguments);
        const date = this.order?.date_order;
        if (date?.isValid) {
            data.extra_data.formated_date_order = date.toFormat("dd/MM/yyyy HH:mm");
        }
        return data;
    },
});
